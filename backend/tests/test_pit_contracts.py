"""Point-in-time data and execution contracts (audit 2026-11-24 I05, I06, I15, I02, I07, I16). Each test pairs a characterisation of the LEGACY
behaviour (kept unchanged for the frozen studies) with the versioned interface for future studies. Invented identities and prices; hand-computed oracles."""
from __future__ import annotations

import datetime as dt
import json
import math

import numpy as np
import pytest

from app.forecast import announce as AN
from app.forecast import announce_store as AS
from app.forecast import execopen as EO
from app.forecast import execsim as ES
from app.forecast import nnprotocol as NP
from app.forecast import pathobs as PO
from app.forecast import pitroster as PR
from app.forecast import releasetiming as RT
from app.forecast.riskfeat import daily_log_returns

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


# ---- I05: the latest version KNOWN by the cutoff ---------------------------------------------------------------------------------------------------
def rec(desc, an_dt="23-Nov-2026 11:00:00", seq="900001", symbol="AAA"):
    return {"symbol": symbol, "an_dt": an_dt, "desc": desc, "seq_id": seq, "attchmntText": desc}


def test_a_backdated_correction_received_later_does_not_erase_the_version_known_earlier(tmp_path):
    st = AS.Store(tmp_path / "ann")
    st.ingest([rec("Outcome of board meeting V1")], "2026-11-23T06:00:00+00:00", "a")
    st.ingest([rec("Outcome of board meeting V2 corrected")], "2026-11-25T06:00:00+00:00", "b")      # same identity, backdated to the same event time
    dates = ("2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26")
    # LEGACY (frozen studies): latest version overall, THEN the retrieval cutoff -> the valid original is lost for the earlier view
    assert AN.load_events_from_store(st, ("AAA.NS",), dates, retrieved_until="2026-11-24T00:00:00+00:00") == []
    # VERSIONED: the latest version among those known by the cutoff
    known = list(AS.iter_known(st, "2026-11-24T00:00:00+00:00"))
    assert [(r["desc"], v) for r, _, v in known] == [("Outcome of board meeting V1", 1)]
    assert [(r["desc"], v) for r, _, v in AS.iter_known(st, "2026-11-26T00:00:00+00:00")] == [("Outcome of board meeting V2 corrected", 2)]
    assert [(k.split("|")[0], v) for k, v, _, _ in AS.iter_versions(st)] == [("AAA", 1), ("AAA", 2)]         # the correction stays a LATER event
    ev = AN.load_events_known_at(st, ("AAA.NS",), dates, "2026-11-24T00:00:00+00:00")
    assert [(k, s) for k, s, _ in ev["events"]] == [(0, 0)] and ev["observed_through_utc"] == "2026-11-23T06:00:00+00:00"


def test_equal_retrieval_times_are_resolved_deterministically(tmp_path):
    st = AS.Store(tmp_path / "ann")
    st.ingest([rec("first")], "2026-11-23T06:00:00+00:00", "a")
    st.ingest([rec("second")], "2026-11-23T06:00:00+00:00", "b")                                       # same instant: the higher version wins, always
    assert [r["desc"] for r, _, _ in AS.iter_known(st, "2026-11-23T06:00:00+00:00")] == ["second"]


def test_missing_vintage_absent_event_and_a_real_event_stay_distinguishable(tmp_path):
    st = AS.Store(tmp_path / "ann")
    dates = ("2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26")
    none = AN.load_events_known_at(st, ("AAA.NS", "BBB.NS"), dates, "2026-11-26T12:00:00+00:00")
    assert none["observed_through_utc"] is None and none["unobserved_from_session"] == 0                # no vintage at all: every session unknown
    st.ingest([rec("Board meeting")], "2026-11-24T12:00:00+00:00", "a")
    ev = AN.load_events_known_at(st, ("AAA.NS", "BBB.NS"), dates, "2026-11-26T12:00:00+00:00")
    assert [(k, s) for k, s, _ in ev["events"]] == [(0, 0)]                                            # AAA: an observed event
    assert ev["unobserved_from_session"] == 2                                                          # BBB on 23-24 Nov: observed zero; 25-26 Nov: unobserved


def test_duplicate_feed_rows_count_once(tmp_path):
    st = AS.Store(tmp_path / "ann")
    out = st.ingest([rec("Board meeting"), rec("Board meeting")], "2026-11-24T12:00:00+00:00", "a")
    assert out["new"] == 1 and len(list(AS.iter_known(st, "2026-11-25T00:00:00+00:00"))) == 1


# ---- I06: strict as-of roster and peer denominators -------------------------------------------------------------------------------------------------
def world():
    D, t = 400, 250
    v = np.full((5, D), np.nan)
    v[0] = 100.0                                         # A
    v[1] = 100.0                                         # B: identical to A through t ...
    v[1, t + 1:] = 10_000.0                              # ... then far more liquid
    v[2, 260:] = 50_000.0                                # C: a future liquid entrant
    v[3, :t + 1] = 50.0                                  # D: less liquid, present
    v[4, ::2] = 90.0                                     # E: trades every other day: too sparse for the trailing liquidity measure (no rank)
    return v, t


def test_future_liquidity_and_a_future_entrant_leave_the_earlier_roster_and_breadth_unchanged():
    v, t = world()
    mom = np.where(np.isfinite(v), 1.0, np.nan)
    mom[3] = -1.0
    r_full = PR.roster_at(v, t, liquid_top=3, min_observed=120)
    r_cut = PR.roster_at(v[:, :t + 1], t, liquid_top=3, min_observed=120)
    assert r_full["members"].tolist() == r_cut["members"].tolist() and r_full["evidence"] == r_cut["evidence"]
    assert set(r_full["members"].tolist()) == {0, 1, 3} and PR.peer_breadth(mom, r_full) == PR.peer_breadth(mom[:, :t + 1], r_cut) == pytest.approx(2 / 3)
    # LEGACY whole-history retention: the future entrant C and the future liquidity change WHO exists before it arrived
    assert 2 in PR.legacy_keep(v, liquid_top=1).tolist() and 2 not in PR.legacy_keep(v[:, :t + 1], liquid_top=1).tolist()


def test_observed_trading_days_are_not_the_index_span():
    v = np.full((1, 300), np.nan)
    v[0, 0:300:2] = 100.0                                # 150 observed days over a 298-session span
    r = PR.roster_at(v, 299, liquid_top=10, min_observed=200, trailing=4)
    assert r["members"].tolist() == [] and PR.legacy_keep(v, liquid_top=10, min_sessions=200, trailing=4).tolist() == [0]        # the legacy index-span rule admits it
    v[0, :] = 100.0
    e = PR.roster_at(v, 299, liquid_top=10, min_observed=120)["evidence"][0]
    assert e["observed_days"] == 300 and e["listing_span_sessions"] == 299 and e["listing_left_censored"] is True    # first seen at the archive start: span unknown


# ---- I15: release timing ------------------------------------------------------------------------------------------------------------------------
def test_day_t_delivery_received_at_1700_is_unavailable_to_a_1530_policy_and_available_to_a_verified_evening_policy():
    t = dt.date(2026, 11, 20)
    obs = RT.Observation(session_date=t, receipt_utc=dt.datetime(2026, 11, 20, 17, 0, tzinfo=IST), source="NSE MTO archive", basis="quantities")
    assert RT.admissible(obs, t, RT.CLOSE_1530)[0] is False
    assert RT.admissible(obs, t, RT.EVENING_1830)[0] is True
    assert RT.admissible(obs, dt.date(2026, 11, 23), RT.CLOSE_1530)[0] is True                       # the next session may use it
    unknown = RT.Observation(session_date=t, receipt_utc=None)
    sessions = [dt.date(2026, 11, 20), dt.date(2026, 11, 23)]
    assert RT.admissible(unknown, t, RT.EVENING_1830, sessions)[0] is False                             # never inferred: an unknown receipt is not same-session
    assert RT.admissible(unknown, dt.date(2026, 11, 23), RT.EVENING_1830, sessions)[0] is True          # admitted only with the declared one-session lag


def test_a_receipt_is_read_from_the_manifest_never_from_a_file_name(tmp_path):
    (tmp_path / "2026-11-20.dat.gz").write_bytes(b"x")
    assert RT.receipt_from_manifest(tmp_path, dt.date(2026, 11, 20)) is None
    (tmp_path / "manifest-2026-11-20.ndjson").write_text(json.dumps({"date": "2026-11-20", "status": "ok", "retrieved_utc": "2026-11-20T12:40:00+00:00"}) + "\n")
    assert RT.receipt_from_manifest(tmp_path, dt.date(2026, 11, 20)) == dt.datetime(2026, 11, 20, 12, 40, tzinfo=dt.timezone.utc)


def test_an_external_event_converts_by_its_zone_on_its_date_across_the_us_dst_change():
    from app.forecast import newsfeat as NF
    from zoneinfo import ZoneInfo
    before = dt.datetime(2026, 3, 4, 14, 0, tzinfo=ZoneInfo("America/New_York")).astimezone(IST)       # EST
    after = dt.datetime(2026, 3, 18, 14, 0, tzinfo=ZoneInfo("America/New_York")).astimezone(IST)       # EDT (from 8 Mar 2026)
    assert before.isoformat()[:16] == "2026-03-05T00:30" and after.isoformat()[:16] == "2026-03-18T23:30"
    dates = ("2026-03-04", "2026-03-05", "2026-03-18", "2026-03-19")
    assert NF.reacting_session("2026-03-04", dates) == 1 and NF.reacting_session("2026-03-18", dates) == 3     # first Indian open after the statement in both


# ---- I02: path and terminal observability ---------------------------------------------------------------------------------------------------------
def window(n=43):
    return np.full(n, 100.0)


def test_an_interior_gap_hides_a_breach_that_the_frozen_clean_flag_cannot_see():
    c = window()
    c[30] = np.nan
    c[31:] = 150.0                                                     # the 100 -> 150 move (log 0.405 > 0.35) happens across the gap
    o = PO.observe(c, 100.0, 41)
    frozen = not bool((np.abs(np.nan_to_num(daily_log_returns(c[None, :]), nan=0.0)) > PO.CAP).any())     # distconfirm.read_outcomes' own expression
    assert o["legacy_clean"] is True and frozen is True                                                   # characterisation of the frozen rule
    assert o["endpoints_observed"] and not o["full_path_observed"] and o["missing_interior"] == [30] and not o["observed_breach"] and o["undetectable_span"]
    c2 = window()
    c2[31:] = 150.0
    o2 = PO.observe(c2, 100.0, 41)
    assert o2["observed_breach"] and not o2["legacy_clean"] and o2["full_path_observed"]
    calm = PO.observe(window(), 100.0, 41)
    assert calm["legacy_clean"] and calm["full_path_observed"] and not calm["observed_breach"] and not calm["undetectable_span"]


def test_an_unresolved_exit_has_unknown_proceeds_and_a_later_split_correction_is_flagged():
    c = window()
    c[41] = np.nan
    o = PO.observe(c, 100.0, 41, price_basis="EXCHANGE_ADJUSTED", action_vintage="2026-11-20")
    assert o["terminal"] == "UNRESOLVED_EXIT" and o["terminal_proceeds"] == "UNKNOWN" and not o["endpoints_observed"] and o["executable_exit"] is None
    later = window()
    later[:25] = 50.0                                                  # a split first published after the origin re-bases the earlier closes
    o2 = PO.observe(window(), 100.0, 41, action_vintage="2026-11-20", later_close=later, later_vintage="2026-12-01")
    assert o2["basis_changed_after_origin"] is True and o2["action_vintage"] == "2026-11-20"
    assert PO.observe(window(), 100.0, 41, later_close=window() * 2)["basis_changed_after_origin"] is False     # a constant rescale changes no return
    assert PO.observe(window(), float("nan"), 41)["terminal"] == "NO_ENTRY"


# ---- I07: opening execution ---------------------------------------------------------------------------------------------------------------------
def exec_world():
    D = 6
    raw_close = np.array([[100.0] * D, [50.0] * D, [20.0] * D])
    raw_open = np.array([[102.0] * D, [51.0] * D, [20.0] * D])
    raw_close[0, 2] = np.nan                                           # name 0: valid open at t+1 = 2, but its close that day is missing
    adv = np.full(3, 1e9)
    return raw_close, raw_open, adv


def test_a_missing_close_on_the_entry_day_cannot_change_the_frozen_order_list_and_cash_reconciles_by_hand():
    raw_close, raw_open, adv = exec_world()
    t = 1
    sc, el = np.array([3.0, 2.0, 1.0]), np.ones(3, bool)
    # LEGACY: the raw open is reconstructed through the entry day's close, so name 0 becomes "not tradable" and name 2 would take its slot
    legacy = ES.ExecData(("d0", "d1", "d2", "d3", "d4", "d5"), raw_open, raw_close, raw_close, np.full((3, 6), 1e6))
    assert not np.isfinite(legacy.raw_open[0, t + 1]) and np.isfinite(legacy.raw_open[2, t + 1])
    pol = EO.OpenPolicy(n_names=2, budget=10_000.0, cost_rate=0.001)
    orders = EO.freeze_orders(t, sc, el, raw_close, adv, pol)
    assert [(o["i"], o["quantity"]) for o in orders["main"]] == [(0, 50), (1, 100)]                # floor(5000/100) = 50, floor(5000/50) = 100
    fills = EO.fill_at_open(orders, raw_open, pol, cash=11_000.0)
    # by hand: 50 x 102 = 5100, cost 5.10; 100 x 51 = 5100, cost 5.10; cash 11000 - 10210.20 = 789.80
    assert [o["state"] for o in fills["orders"]] == ["FILLED", "FILLED"] and fills["invested"] == 10_200.0
    assert math.isclose(fills["costs"], 10.2) and math.isclose(fills["cash_end"], 789.8) and fills["reconciles"]
    v = EO.value_at(fills, raw_close, 2, pol)
    assert v["valuation"] == "UNRESOLVED" and v["unresolved_positions"] == [0] and v["known_gross"] == 100 * 50.0      # never imputed


def test_an_unfilled_order_keeps_its_cash_unless_a_declared_reserve_fills_at_its_declared_time_and_price():
    raw_close, raw_open, adv = exec_world()
    raw_open[0, 2] = np.nan                                            # no open at t+1 for name 0 (a halt)
    sc, el = np.array([3.0, 2.0, 1.0]), np.ones(3, bool)
    plain = EO.OpenPolicy(n_names=2, budget=10_000.0, cost_rate=0.0)
    f = EO.fill_at_open(EO.freeze_orders(1, sc, el, raw_close, adv, plain), raw_open, plain)
    assert f["states"]["UNFILLED_NO_OPEN"] == 1 and f["reserve_fills"] == [] and f["cash_end"] == 10_000.0 - 5100.0      # the idle cash stays cash
    res = EO.OpenPolicy(n_names=2, budget=10_000.0, cost_rate=0.0, reserve=EO.Reserve(size=1))
    o = EO.freeze_orders(1, sc, el, raw_close, adv, res)
    assert [x["i"] for x in o["reserve"]] == [2] and o["reserve"][0]["quantity"] == 250                   # frozen with the main list: floor(5000/20)
    f2 = EO.fill_at_open(o, raw_open, res, cash=12_000.0)
    assert f2["reserve_fills"][0]["when"] == "OPEN_T_PLUS_2" and f2["reserve_fills"][0]["fill_price"] == 20.0 and f2["cash_end"] == 12_000.0 - 5100.0 - 5000.0 and f2["reconciles"]
    f3 = EO.fill_at_open(EO.freeze_orders(1, sc, el, raw_close, adv, plain), raw_open, plain, later_bars=np.array([True, True, True]))
    assert f3["orders"][0]["state"] == "UNKNOWN_FILL"                                                    # an unknown open with later bars: no price is assumed


# ---- I16: tied rank targets -------------------------------------------------------------------------------------------------------------------
def test_tied_targets_are_permutation_invariant_in_the_future_version_and_the_legacy_is_reproducible():
    rng = np.random.default_rng(7)
    y = np.round(rng.normal(size=30), 1)                               # rounded: many ties
    y[3] = y[7] = 0.25
    m = np.ones(30, bool)
    m[5] = False
    y[9] = np.nan
    perm = rng.permutation(30)
    t2, ok2 = NP.rank_target_v2(y, m)
    p2, _ = NP.rank_target_v2(y[perm], m[perm])
    assert np.allclose(t2[perm], p2) and t2[3] == t2[7] and not ok2[5] and not ok2[9] and t2[9] == 0
    t1, _ = NP.rank_target(y, m)
    p1, _ = NP.rank_target(y[perm], m[perm])
    assert not np.allclose(t1[perm], p1)                               # LEGACY: equal outcomes get different targets depending on row order
    assert np.array_equal(NP.rank_target(y, m)[0], t1)                 # and stays exactly reproducible
    distinct = np.arange(25.0)
    assert np.allclose(NP.rank_target_v2(distinct, np.ones(25, bool))[0], NP.rank_target(distinct, np.ones(25, bool))[0])      # no ties: identical
    tied, okt = NP.rank_target_v2(np.ones(25), np.ones(25, bool))
    assert okt.all() and np.allclose(tied, 0.0)                        # all tied: everyone at the centre
    few, okf = NP.rank_target_v2(np.ones(5), np.ones(5, bool))
    assert not okf.any()
