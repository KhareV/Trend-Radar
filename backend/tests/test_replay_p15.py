"""P15 point-in-time replay: golden oracles, bitemporal selection, survivorship, corporate-action and outcome separation."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from app.data.corporate_actions import CorporateAction
from app.research import archive_builders as B
from app.research.archive_contracts import ArchiveError, iso_instant, parse_instant
from app.research.replay import replay, universe_at
from tests.p15_world import (publish_generation, D, DAYS, IST, N, RATES, SPLIT_EX, UTC, after_close, bar, close_utc, golden_excess, golden_mom, golden_rs, ist, lid, make_world, price, standard_world, t_main)

U = "U_FIXTURE"


def run(w, t=None, **kw):
    return replay(w.store, as_of_utc=t or t_main(), universe_id=U, **kw)


def by(result):
    return {r["listing_id"]: r for r in result["records"]}


def test_factors_and_ranks_equal_the_independent_closed_form_oracle(tmp_path):
    w = standard_world(tmp_path)
    res = run(w)
    rec = by(res)
    assert res["decision_session"] == DAYS[D].isoformat()
    for name, rate in (("AAA", .0010), ("BBB", .0015), ("CCC", .0005), ("DEL", .0020), ("SPL", .0011), ("REP", .0009)):
        f = rec[lid(name)]["factors"]
        assert f["rs_raw"]["state"] == "VALID" and f["rs_raw"]["value"] == pytest.approx(golden_rs(rate), rel=1e-9, abs=1e-12), name
        assert f["momentum_12_1"]["value"] == pytest.approx(golden_mom(rate), rel=1e-9, abs=1e-12), name
        assert f["excess_return_63"]["value"] == pytest.approx(golden_excess(rate, RATES["BENCH"]), rel=1e-7, abs=1e-12), name
        assert f["high_proximity"]["value"] == pytest.approx(100.0)                                  # a rising series closes at its 252-session high
    # hand-ordered by rate: DEL .0020 > BBB .0015 > SPL .0011 > AAA .0010 > REP .0009 > CCC .0005
    order = ["DEL", "BBB", "SPL", "AAA", "REP", "CCC"]
    for position, name in enumerate(order, start=1):
        r = rec[lid(name)]["ranks"]["rs_raw"]
        assert r["rank"] == position and r["percentile"] == pytest.approx((6 - position) / 5 * 100), name
    assert res["cohorts"]["rs_raw"] == {"cohort_size": 6, "state": "RANKED"}
    assert res["validity"] == "SYNTHETIC_FIXTURE_ONLY" and res["empirical_use"].startswith("BLOCKED")
    assert res["claims"] == {"survivorship_bias_free": False, "forecasting_validated": False, "empirically_validated": False}


def test_universe_is_the_historical_one_not_todays_survivors(tmp_path):
    w = standard_world(tmp_path)
    at_330 = {m["listing_id"]: m for m in universe_at(w.store, as_of_utc=after_close(330), universe_id=U, archive_as_of=None)["universe"]["listings"]}
    at_main = {m["listing_id"] for m in universe_at(w.store, as_of_utc=t_main(), universe_id=U, archive_as_of=None)["universe"]["listings"]}
    assert lid("EARLY") in at_330 and lid("EARLY") not in at_main                       # a former member that was delisted before the later date
    assert lid("DEL") in at_330 and lid("DEL") in at_main                              # delisted AFTER the cutoff: still a member at the cutoff
    assert lid("IPO") not in at_330 and lid("IPO") in at_main                          # not yet listed at 330
    assert lid("LATE") not in at_main                                                  # effective from 300 but learned after the cutoff
    later = {m["listing_id"]: m for m in universe_at(w.store, as_of_utc=after_close(D + 6), universe_id=U, archive_as_of=None)["universe"]["listings"]}
    assert lid("LATE") in later and later[lid("LATE")]["member_since"] == DAYS[300].isoformat()
    full = universe_at(w.store, as_of_utc=t_main(), universe_id=U, archive_as_of=None)
    reasons = {(e["listing_id"], e["reason"]) for e in full["universe"]["excluded"]}
    assert (lid("EARLY"), "NOT_EFFECTIVE_AT_SESSION") in reasons
    assert full["survivorship"]["members_later_delisted"]["label"] == "REALIZED_AFTER_DECISION"
    assert lid("DEL") in full["survivorship"]["members_later_delisted"]["listing_ids"]
    assert "NO_SURVIVORSHIP_BIAS_FREE_CLAIM" in full["survivorship"]["warnings"] and "SYNTHETIC_UNIVERSE_NOT_A_REAL_HISTORICAL_CONSTITUENT_LIST" in full["survivorship"]["warnings"]


def test_a_reused_ticker_belongs_to_whoever_held_it_then(tmp_path):
    w = standard_world(tmp_path)
    for k, expected in ((150, "lst_reuse1"), (199, "lst_reuse1"), (200, "lst_reuse2"), (250, "lst_reuse2")):
        members = universe_at(w.store, as_of_utc=after_close(k), universe_id=U, archive_as_of=None)["universe"]["listings"]
        holders = [m["listing_id"] for m in members if m["symbol_at_session"] == "REUSE"]
        assert holders == [expected], k


def test_an_ipo_is_a_member_from_its_first_session_with_insufficient_history_not_a_neutral_score(tmp_path):
    w = standard_world(tmp_path)
    r = by(run(w))[lid("IPO")]
    assert r["sessions_since_listing"] == D - 370 + 1
    assert {f["state"] for f in r["factors"].values()} == {"INSUFFICIENT_HISTORY"} and all(f["value"] is None for f in r["factors"].values())
    assert r["ranks"]["rs_raw"] is None and r["state"] == "PARTIAL_FACTORS"
    first = universe_at(w.store, as_of_utc=after_close(370), universe_id=U, archive_as_of=None)["universe"]["listings"]
    assert lid("IPO") in {m["listing_id"] for m in first}                              # member on the first session...
    before = universe_at(w.store, as_of_utc=after_close(369), universe_id=U, archive_as_of=None)["universe"]["listings"]
    assert lid("IPO") not in {m["listing_id"] for m in before}                         # ...and not the session before


def test_a_cohort_of_zero_or_one_is_stated_not_ranked(tmp_path):
    w = standard_world(tmp_path)
    early = run(w, after_close(100))                                                   # nobody has 253 sessions yet
    assert early["cohorts"]["rs_raw"] == {"cohort_size": 0, "state": "COHORT_EMPTY"}
    assert all(r["ranks"]["rs_raw"] is None for r in early["records"])
    assert {r["factors"][f]["state"] for r in early["records"] for f in ("rs_raw", "momentum_12_1", "high_proximity")} == {"INSUFFICIENT_HISTORY"}
    unknown = run(w, datetime(2023, 12, 20, tzinfo=UTC))
    assert unknown["validity"] == "UNREPRODUCIBLE" and unknown["records"] == []


def test_a_cohort_below_the_percentile_minimum_has_ranks_but_no_percentile(tmp_path):
    w = make_world(tmp_path)
    w.build_master()
    w.commit_calendar()
    w.commit("SECURITY_MASTER", w.master_records(), "m")
    w.commit("UNIVERSE_MEMBERSHIP", [r for r in w.member_records() if r["listing_id"] in (lid("AAA"), lid("BBB"), lid("CCC"))], "u", universe_id=U)
    w.commit("PRICE_BARS", B.bar_records(w.series_bars("AAA") + w.series_bars("BBB") + w.series_bars("CCC")), "b")
    res = run(w, after_close(300))
    cohort = res["cohorts"]["rs_raw"]
    assert cohort["cohort_size"] == 3 and cohort["state"] == "COHORT_BELOW_MINIMUM_FOR_PERCENTILE"
    ranked = [r["ranks"]["rs_raw"] for r in res["records"] if r["ranks"]["rs_raw"]]
    assert ranked and all(r["percentile"] is None and r["rank"] >= 1 for r in ranked)


def test_the_decision_session_comes_from_the_calendar_not_the_utc_date(tmp_path):
    w = standard_world(tmp_path)
    friday = next(k for k in range(300, 380) if DAYS[k].weekday() == 4)
    cases = [
        (datetime.combine(DAYS[friday], datetime.min.time(), tzinfo=UTC).replace(hour=19), friday),        # Fri 19:00Z = Sat 00:30 IST: still Friday's close
        (datetime.combine(DAYS[friday + 1], datetime.min.time(), tzinfo=UTC).replace(hour=3), friday),      # Mon 03:00Z = Mon 08:30 IST, pre-open: previous Friday
        (close_utc(DAYS[friday]) - timedelta(seconds=1), friday - 1),                                      # one second before the close: not closed yet
    ]
    for t, expected in cases:
        assert run(w, t)["decision_session"] == DAYS[expected].isoformat(), t
    exactly = run(w, close_utc(DAYS[friday]))                                                          # the instant of the close: closed, but its bars are not available yet
    assert exactly["decision_session"] == DAYS[friday].isoformat()
    assert {r["factors"]["rs_raw"]["state"] for r in exactly["records"] if r["sessions_since_listing"] > 253} == {"STALE"}
    ok = run(w, close_utc(DAYS[friday]) + timedelta(minutes=30))
    assert {r["factors"]["rs_raw"]["state"] for r in ok["records"] if r["sessions_since_listing"] > 253} == {"VALID"}


def test_a_future_split_cannot_change_a_feature_known_before_it(tmp_path):
    base = standard_world(tmp_path / "plain")
    withact = standard_world(tmp_path / "with")
    split = CorporateAction("ins_spl", "SPLIT", ist(DAYS[SPLIT_EX - 1], 18, 30), DAYS[SPLIT_EX], DAYS[SPLIT_EX], ist(DAYS[SPLIT_EX - 1], 18, 30), ist(DAYS[SPLIT_EX - 1], 18, 30), "2", "act-1", "synthetic_fixture")
    withact.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    withact.commit("CORPORATE_ACTIONS", B.action_records([split]), "actions-v1")
    for k in (D, SPLIT_EX - 2):                                                       # before the announcement, whatever the archive holds today
        t = after_close(k)
        a, b = run(base, t), run(withact, t)
        assert by(a)[lid("SPL")]["factors"] == by(b)[lid("SPL")]["factors"]
        assert by(b)[lid("SPL")]["inputs"]["actions_applied"] == []
    t_announced_not_effective = ist(DAYS[SPLIT_EX - 1], 19, 0)                         # announced 18:30 IST the evening before the ex-date
    same = by(run(withact, t_announced_not_effective))[lid("SPL")]
    assert same["inputs"]["actions_applied"] == [] and same["inputs"]["actions_known_not_yet_effective"] == ["act-1"]      # known, but its ex-date is a session away
    assert same["factors"]["rs_raw"]["value"] == pytest.approx(golden_rs(RATES["SPL"]), rel=1e-9)   # no bar after the ex-date exists yet: nothing to adjust, nothing broken


def test_after_hours_announcement_is_unknown_until_the_announcement_instant(tmp_path):
    w = standard_world(tmp_path)
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    announced = ist(DAYS[SPLIT_EX - 1], 18, 30)
    w.commit("CORPORATE_ACTIONS", B.action_records([CorporateAction("ins_spl", "SPLIT", announced, DAYS[SPLIT_EX], DAYS[SPLIT_EX], announced, announced, "2", "act-1", "synthetic_fixture")]), "actions-v1")
    before = by(run(w, ist(DAYS[SPLIT_EX - 1], 18, 29)))[lid("SPL")]
    after = by(run(w, ist(DAYS[SPLIT_EX - 1], 18, 31)))[lid("SPL")]
    assert before["inputs"]["actions_applied"] == [] and before["inputs"]["actions_known_not_yet_effective"] == []
    assert after["inputs"]["actions_applied"] == [] and after["inputs"]["actions_known_not_yet_effective"] == ["act-1"]
    # once the ex-date session has traded, the pre-split bars are re-based, so the factor equals the continuous-growth closed form
    later = by(run(w, after_close(SPLIT_EX + 3)))[lid("SPL")]
    assert later["inputs"]["actions_applied"] == ["act-1"]
    shifted = golden_rs(RATES["SPL"])
    assert later["factors"]["rs_raw"]["value"] == pytest.approx(shifted, rel=1e-9)
    # ... and without the action in the archive the raw halving is visible in the factor, because the archive then genuinely knows nothing about it
    plain = standard_world(tmp_path / "plain")
    raw = by(run(plain, after_close(SPLIT_EX + 3)))[lid("SPL")]
    assert raw["factors"]["rs_raw"]["value"] < shifted - 0.2


def test_a_later_vendor_reprice_is_invisible_before_it_was_available_and_visible_after(tmp_path):
    w = standard_world(tmp_path)
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    repriced = bar(lid("REP"), D - 1, price(RATES["REP"], D - 1) * 1.05, revision="r2", available_at=after_close(D + 5))
    w.commit("PRICE_BARS", B.bar_records([repriced]), "bars-reprice")
    at = by(run(w))[lid("REP")]
    assert at["inputs"]["revisions_used"] == ["r1"] and at["factors"]["rs_raw"]["value"] == pytest.approx(golden_rs(RATES["REP"]), rel=1e-9)
    assert "audit_excluded_after_cutoff" not in at and "audit_after_cutoff" in run(w)               # counted for audit only, outside the records and outside the result hash
    assert run(w)["audit_after_cutoff"]["listings"][lid("REP")]["later_revisions"] >= 1
    later = by(run(w, after_close(D + 6)))[lid("REP")]
    assert "r2" in later["inputs"]["revisions_used"]
    and_before = replay(w.store, as_of_utc=t_main(), universe_id=U, archive_as_of=datetime(2026, 1, 20, tzinfo=UTC))      # the archive as it stood before the reprice was stored
    assert by(and_before)[lid("REP")]["factors"] == at["factors"]
    assert and_before["provenance"]["manifest_hash"] != run(w)["provenance"]["manifest_hash"]       # different dataset set, different reproducibility manifest


def test_vendor_adjusted_quarantined_and_impossible_bars_never_feed_a_factor(tmp_path):
    w = standard_world(tmp_path)
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    k = D
    from app.data.market_contract import PriceBasis, QualityState
    w.commit("PRICE_BARS", B.bar_records([bar(lid("AAA"), k, 1.0, revision="vendor", basis=PriceBasis.VENDOR_ADJUSTED, available_at=close_utc(DAYS[k]) + timedelta(minutes=45)),
                                          bar(lid("BBB"), k, 1.0, revision="bad", quality=QualityState.QUARANTINED, available_at=close_utc(DAYS[k]) + timedelta(minutes=45))]), "bars-bad")
    res = by(run(w))
    assert res[lid("AAA")]["inputs"]["revisions_used"] == ["r1"] and res[lid("AAA")]["factors"]["rs_raw"]["state"] == "VALID"                  # a different basis is a different series: r1 stands
    assert res[lid("BBB")]["factors"]["rs_raw"]["state"] == "STALE" and res[lid("BBB")]["inputs"]["bar_reasons"][DAYS[D].isoformat()] == "QUARANTINED_BAR"      # the NEWEST word is bad: no silent fallback to r1
    from app.research.asof import ArchiveView, as_known_series
    early = B.bar_records([bar("lst_x", 5, 10.0, revision="early", available_at=close_utc(DAYS[5]) - timedelta(hours=1))])
    from app.research.archive_contracts import iso_instant as _iso
    session = {"session_date": DAYS[5].isoformat(), "close_at_utc": _iso(close_utc(DAYS[5]))}
    out = as_known_series(ArchiveView(records={"PRICE_BARS": early}), "PRICE_BARS", "lst_x", None, after_close(6), [session], adjust=False)
    assert out["state"] == "NO_BARS" and out["reasons"][DAYS[5].isoformat()] == "AVAILABLE_BEFORE_SESSION_CLOSE"                 # a bar that 'existed' before its session closed is impossible
    with pytest.raises(ArchiveError) as exc:
        run(w, price_basis="VENDOR_ADJUSTED")
    assert exc.value.code == "PRICE_BASIS_NOT_POINT_IN_TIME"


def test_a_restated_quarterly_report_shows_the_version_known_at_the_cutoff(tmp_path):
    w = standard_world(tmp_path)
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    rows = [B.financial_record(issuer_id="iss_aaa", concept="Revenue", period_end="2024-12-31", value=100.0, unit="INR_CR", revision_no=1, published_at=after_close(300), available_at=after_close(300), source_id="synthetic_fixture"),
            B.financial_record(issuer_id="iss_aaa", concept="Revenue", period_end="2024-12-31", value=93.0, unit="INR_CR", revision_no=2, published_at=after_close(D + 8), available_at=after_close(D + 8), source_id="synthetic_fixture")]
    w.commit("FINANCIAL_VINTAGES", rows, "fin-v1")
    def facts(t):
        out = run(w, t, include_financials=True)["financials"]
        return [f for i in out["issuers"] if i["issuer_id"] == "iss_aaa" for f in i["facts"]]
    assert [f["value"] for f in facts(t_main())] == [100.0]                               # the restatement did not exist yet
    assert [(f["value"], f["revision_no"]) for f in facts(after_close(D + 9))] == [(93.0, 2)]
    assert run(w, after_close(250), include_financials=True)["financials"]["state"] == "NO_FACTS_KNOWN_AT_AS_OF"
    plain = standard_world(tmp_path / "p2")
    assert run(plain, include_financials=True)["financials"]["state"] == "UNAVAILABLE"        # no dataset: stated, never an empty "all clear"


def test_missing_benchmark_sessions_are_reported_and_only_block_what_needs_them(tmp_path):
    w = standard_world(tmp_path)
    res = run(w)
    assert res["benchmark"]["state"] == "GAPS" and DAYS[320].isoformat() in res["benchmark"]["missing_sessions"]
    assert by(res)[lid("AAA")]["factors"]["excess_return_63"]["state"] == "VALID"          # the gap (320) is not an endpoint of the 63-session window ending at 380
    near = by(run(w, after_close(383)))[lid("AAA")]["factors"]                              # the window now STARTS on the missing session
    assert near["excess_return_63"]["state"] == "MISSING_INPUT" and near["excess_return_63"]["reason"].startswith("BENCHMARK_SESSION_MISSING:" + DAYS[320].isoformat())
    assert near["rs_raw"]["state"] == "VALID"
    nobench = standard_world(tmp_path / "nb")
    # a world with no benchmark dataset at all
    import shutil
    solo = make_world(tmp_path / "solo")
    solo.build_master()
    solo.commit_calendar()
    solo.commit("SECURITY_MASTER", solo.master_records(), "m")
    solo.commit("UNIVERSE_MEMBERSHIP", solo.member_records(), "u", universe_id=U)
    solo.commit("PRICE_BARS", B.bar_records(solo.series_bars("AAA") + solo.series_bars("BBB")), "b")
    r = by(run(solo))
    assert r[lid("AAA")]["factors"]["excess_return_63"]["reason"] == "BENCHMARK_UNAVAILABLE" and r[lid("AAA")]["factors"]["rs_raw"]["state"] == "VALID"
    assert run(solo)["benchmark"]["state"] == "MISSING"
    del nobench, shutil


def test_a_missing_session_inside_the_window_is_missing_input_not_an_interpolated_value(tmp_path):
    w = make_world(tmp_path)
    w.build_master()
    w.commit_calendar()
    w.commit("SECURITY_MASTER", w.master_records(), "m")
    w.commit("UNIVERSE_MEMBERSHIP", w.member_records(), "u", universe_id=U)
    w.commit("PRICE_BARS", B.bar_records(w.series_bars("AAA", skip=(300,)) + w.series_bars("BBB")), "b")
    r = by(run(w))
    assert r[lid("AAA")]["factors"]["rs_raw"]["state"] == "MISSING_INPUT" and r[lid("AAA")]["factors"]["rs_raw"]["reason"] == "MISSING_SESSIONS_IN_WINDOW:1"
    assert r[lid("AAA")]["inputs"]["missing_sessions"] == [DAYS[300].isoformat()]
    assert r[lid("BBB")]["factors"]["rs_raw"]["state"] == "VALID"
    assert r[lid("AAA")]["ranks"]["rs_raw"] is None


def test_market_holidays_are_not_gaps_on_a_real_calendar_and_are_flagged_on_a_synthetic_one(tmp_path):
    holidays = (100, 250, 330)
    w = standard_world(tmp_path / "real", calendar_basis="SYNTHETIC_EXPLICIT_HOLIDAYS", holidays=holidays)
    res = run(w)
    rec = by(res)[lid("AAA")]["factors"]
    assert rec["rs_raw"]["state"] == "VALID" and rec["rs_raw"]["value"] == pytest.approx(golden_rs(.0010), rel=1e-9)      # closes indexed by trading ordinal: holidays leave no hole
    assert res["clocks"]["calendar_basis"] == "SYNTHETIC_EXPLICIT_HOLIDAYS" and res["calendar"]["holidays_verified"] is False and res["calendar"]["weekdays_without_record"] == []      # explicit CLOSED rows, but a fixture list
    synth = standard_world(tmp_path / "synth")
    s = run(synth)
    assert s["clocks"]["calendar_basis"] == "SYNTHETIC_WEEKDAY_ONLY" and s["calendar"]["holidays_verified"] is False
    assert s["validity"] == "SYNTHETIC_FIXTURE_ONLY"


def test_a_real_calendar_with_an_unrecorded_weekday_reports_the_unknown_weekday(tmp_path):
    w = make_world(tmp_path)
    w.build_master()
    recs = [r for r in B.session_records([s for s in __import__("tests.p15_world", fromlist=["sessions"]).sessions()], calendar_basis="SYNTHETIC_EXPLICIT_HOLIDAYS", available_at=datetime(2023, 12, 1, tzinfo=UTC)) if r["session_date"] != DAYS[340].isoformat()]
    w.commit("SESSIONS", recs, "cal-gap")
    w.commit("SECURITY_MASTER", w.master_records(), "m")
    w.commit("UNIVERSE_MEMBERSHIP", w.member_records(), "u", universe_id=U)
    w.commit("PRICE_BARS", B.bar_records(w.series_bars("AAA")), "b")
    res = run(w)
    assert res["calendar"]["weekdays_without_record"] == [DAYS[340].isoformat()]            # unknown, not assumed a holiday
    assert res["validity"] == "UNREPRODUCIBLE" and res["gaps"] == [{"kind": "SESSIONS", "reason": "CALENDAR_HAS_UNRECORDED_WEEKDAYS"}] and res["records"] == []      # the window would silently shift


def test_missing_vintages_are_unreproducible_with_the_reason_never_an_approximation(tmp_path):
    w = standard_world(tmp_path)
    early = replay(w.store, as_of_utc=t_main(), universe_id=U, archive_as_of=datetime(2025, 12, 31, tzinfo=UTC))       # before anything was archived
    assert early["validity"] == "UNREPRODUCIBLE" and early["records"] == [] and {g["kind"] for g in early["gaps"]} >= {"PRICE_BARS", "SESSIONS"}
    no_bars = make_world(tmp_path / "nobars")
    no_bars.build_master()
    no_bars.commit_calendar()
    no_bars.commit("SECURITY_MASTER", no_bars.master_records(), "m")
    no_bars.commit("UNIVERSE_MEMBERSHIP", no_bars.member_records(), "u", universe_id=U)
    r = run(no_bars)
    assert r["validity"] == "UNREPRODUCIBLE" and r["gaps"] == [{"kind": "PRICE_BARS", "reason": "NO_DATASET"}] and r["records"] == [] and r["universe"] is None
    assert replay(w.store, as_of_utc=t_main(), universe_id="U_OTHER")["validity"] == "UNREPRODUCIBLE"
    with pytest.raises(ArchiveError) as exc:
        replay(w.store, as_of_utc=t_main() + timedelta(days=4000), universe_id=U)
    assert exc.value.code == "AS_OF_AFTER_ARCHIVE_TIME"
    with pytest.raises(ArchiveError):
        replay(w.store, as_of_utc=datetime(2025, 1, 1), universe_id=U)                         # naive instants are refused


def test_replay_is_deterministic_and_its_manifest_names_the_exact_datasets(tmp_path):
    w = standard_world(tmp_path)
    a, b = run(w), run(w)
    assert a["provenance"]["manifest_hash"] == b["provenance"]["manifest_hash"] and a["provenance"]["result_hash"] == b["provenance"]["result_hash"]
    kinds = {d["kind"] for d in a["provenance"]["datasets"]}
    assert {"SESSIONS", "SECURITY_MASTER", "UNIVERSE_MEMBERSHIP", "PRICE_BARS", "BENCHMARK_BARS"} <= kinds
    assert all(len(d["content_hash"]) == 64 and len(d["manifest_hash"]) == 64 for d in a["provenance"]["datasets"])
    other = run(w, after_close(D - 1))
    assert other["provenance"]["manifest_hash"] != a["provenance"]["manifest_hash"] and other["provenance"]["result_hash"] != a["provenance"]["result_hash"]


def test_a_replay_never_references_evidence_unavailable_at_the_cutoff(tmp_path):
    """The universal PIT property: for several cutoffs, every record the inputs name was available by then (checked against the raw archive)."""
    w = standard_world(tmp_path)
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    announced = ist(DAYS[SPLIT_EX - 1], 18, 30)
    w.commit("CORPORATE_ACTIONS", B.action_records([CorporateAction("ins_spl", "SPLIT", announced, DAYS[SPLIT_EX], DAYS[SPLIT_EX], announced, announced, "2", "act-1", "synthetic_fixture")]), "actions-v1")
    w.commit("PRICE_BARS", B.bar_records([bar(lid("REP"), D - 1, 123.0, revision="r2", available_at=after_close(D + 5))]), "bars-reprice")
    w.commit("FINANCIAL_VINTAGES", [B.financial_record(issuer_id="iss_aaa", concept="Revenue", period_end="2024-12-31", value=1.0, unit="INR_CR", revision_no=n, published_at=after_close(k), available_at=after_close(k), source_id="synthetic_fixture")
                                    for n, k in ((1, 300), (2, D + 8))], "fin")
    bars = {(r["listing_id"], r["session_date"], r["revision_id"]): r for r in w.store.load_records(w.store.datasets(kind="PRICE_BARS")[0]["dataset_id"]) + w.store.load_records(w.store.datasets(kind="PRICE_BARS")[1]["dataset_id"])}
    actions = {r["revision_id"]: r for r in w.store.load_records(w.store.datasets(kind="CORPORATE_ACTIONS")[0]["dataset_id"])}
    for k in (270, 300, D, D + 3, D + 6, SPLIT_EX - 1, SPLIT_EX + 2):
        t = after_close(k)
        res = run(w, t, include_financials=True)
        for rec in res["records"]:
            for revision in rec["inputs"]["revisions_used"]:
                matches = [b for (l, d, rv), b in bars.items() if l == rec["listing_id"] and rv == revision]
                assert matches and all(parse_instant(b["available_at"]) <= t for b in matches if b["session_date"] <= res["decision_session"]), (k, rec["listing_id"], revision)
            for action in rec["inputs"]["actions_applied"]:
                assert parse_instant(actions[action]["available_at"]) <= t
        for m in res["universe"]["listings"]:
            assert parse_instant(m["known_at"]) <= t
        for issuer in (res["financials"] or {}).get("issuers", []):
            assert all(parse_instant(f["available_at"]) <= t for f in issuer["facts"])
        assert parse_instant(res["clocks"]["decision_session_close_utc"]) <= t


def test_a_realized_outcome_is_a_separate_labelled_block_that_never_changes_the_inputs(tmp_path):
    w = standard_world(tmp_path)
    plain = run(w)
    with_outcome = run(w, outcome_horizon=5)
    assert with_outcome["records"] == plain["records"] and with_outcome["cohorts"] == plain["cohorts"]         # inputs identical
    out = with_outcome["outcome"]
    assert out["label"] == "REALIZED_AFTER_DECISION" and out["end_session"] == DAYS[D + 5].isoformat()
    items = {i["listing_id"]: i for i in out["items"]}
    assert items[lid("AAA")]["state"] == "REALIZED" and items[lid("AAA")]["price_change"] == pytest.approx((1.001) ** 5 - 1, rel=1e-9)
    assert items[lid("DEL")]["state"] == "REALIZED"
    far = run(w, outcome_horizon=12)["outcome"]
    fi = {i["listing_id"]: i for i in far["items"]}
    assert fi[lid("DEL")]["state"] == "DELISTED_BEFORE_HORIZON" and fi[lid("DEL")]["price_change"] is None          # delisted at D+10: no invented return
    assert run(w, after_close(N - 3), outcome_horizon=10)["outcome"]["state"] == "HORIZON_NOT_REACHED_IN_ARCHIVE"
    with pytest.raises(ArchiveError):
        run(w, outcome_horizon=0)


def test_a_later_split_belongs_to_the_outcome_only_and_is_applied_there(tmp_path):
    w = standard_world(tmp_path)
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    announced = ist(DAYS[SPLIT_EX - 1], 18, 30)
    w.commit("CORPORATE_ACTIONS", B.action_records([CorporateAction("ins_spl", "SPLIT", announced, DAYS[SPLIT_EX], DAYS[SPLIT_EX], announced, announced, "2", "act-1", "synthetic_fixture")]), "actions-v1")
    res = run(w, after_close(SPLIT_EX - 5), outcome_horizon=8)              # the split falls inside the outcome window
    assert by(res)[lid("SPL")]["inputs"]["actions_applied"] == []            # not an input at the decision
    item = {i["listing_id"]: i for i in res["outcome"]["items"]}[lid("SPL")]
    assert item["actions_applied"] == ["act-1"] and item["price_change"] == pytest.approx((1.0011) ** 8 - 1, rel=1e-9)     # the realized change is continuous once re-based, not -50%


# ---------------------------------------------------------------- saved generations (P03/P05/P08 integration)
def test_a_saved_generation_is_replayed_as_stored_at_the_time_it_was_known(tmp_path):
    w = standard_world(tmp_path / "w")
    store, pins = publish_generation(tmp_path, w, [(D, after_close(D, 45)), (D + 3, after_close(D + 3, 45))])
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    for pin in pins:
        w.commit("SAVED_OBSERVATIONS", B.generation_records(store, pin, method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE"), f"gen-{pin.scan_run_id[:8]}")
    first = run(w, method_id="legacy_v1")
    assert first["saved"]["state"] == "AVAILABLE" and first["saved"]["scan_run_id"] == pins[0].scan_run_id and first["saved"]["item_count"] == 6
    assert first["saved"]["recomputable_as_known"] is False and first["saved"]["price_basis"] == "VENDOR_ADJUSTED/UNKNOWN_VINTAGE" and first["records"] == []
    assert first["saved"]["universe_check"]["in_generation_not_in_pit_universe"] == []
    assert lid("EARLY") not in {i["listing_id"] for i in first["saved"]["items"]}
    assert first["validity"] == "SYNTHETIC_FIXTURE_ONLY"
    later = run(w, after_close(D + 4), method_id="legacy_v1")
    assert later["saved"]["scan_run_id"] == pins[1].scan_run_id                       # the newer generation, because it was published by then
    before = run(w, after_close(D - 20), method_id="legacy_v1")
    assert before["validity"] == "UNREPRODUCIBLE" and before["gaps"] == [{"kind": "SAVED_OBSERVATIONS", "reason": "NO_SAVED_GENERATION_AT_AS_OF"}]
    assert first["saved"]["items"] == [dict(i) for i in first["saved"]["items"]]


def test_a_saved_screen_can_be_replayed_over_the_historical_generation(tmp_path):
    w = standard_world(tmp_path / "w")
    store, pins = publish_generation(tmp_path, w, [(D, after_close(D, 45))])
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    w.commit("SAVED_OBSERVATIONS", B.generation_records(store, pins[0], method_id="legacy_v1", price_basis="VENDOR_ADJUSTED/UNKNOWN_VINTAGE"), "gen")
    screen = {"version": "P08_AST_V1", "root": {"kind": "predicate", "field": "composite_score", "op": "gte", "value": 40}}
    out = run(w, method_id="legacy_v1", screen=screen)["saved"]["screen"]
    assert out["eligible"] == 6 and out["total"] == 3 and {r["values"]["composite_score"] >= 40 for r in out["items"]} == {True}
    with pytest.raises(ArchiveError) as exc:
        run(w, method_id="legacy_v1", screen={"version": "P08_AST_V1", "root": {"kind": "predicate", "field": "no_such_field", "op": "eq", "value": 1}})
    assert exc.value.code == "INVALID_SCREEN"


# ---------------------------------------------------------------- rights: unknown blocks, grants allow, revocation is immediate
def test_licensed_data_replays_only_while_the_right_stands_and_never_claims_validation(tmp_path):
    from tests.test_archive_p15 import licensed_registry
    registry = licensed_registry()
    w = standard_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    res = replay(w.store, as_of_utc=t_main(), universe_id=U, registry=registry)
    assert res["validity"] == "VALID_PIT_REPLAY" and res["empirical_use"] == "PERMITTED_BY_RIGHTS_NOT_VALIDATED"
    assert res["claims"]["survivorship_bias_free"] is False and res["claims"]["empirically_validated"] is False and res["claims"]["forecasting_validated"] is False
    assert any("SURVIVORSHIP" in x for x in res["survivorship"]["warnings"]) and "SYNTHETIC_UNIVERSE_NOT_A_REAL_HISTORICAL_CONSTITUENT_LIST" not in res["survivorship"]["warnings"]
    revoked = replay(w.store, as_of_utc=t_main(), universe_id=U, registry=licensed_registry(revoked=True))
    assert revoked["validity"] == "RIGHTS_BLOCKED" and revoked["records"] == [] and revoked["universe"] is None and revoked["empirical_use"] == "BLOCKED"
    assert {g["reason"] for g in revoked["gaps"]} <= {"RIGHTS_BLOCKED", "PARTIAL_RIGHTS_BLOCKED", "NO_DATASET"} and revoked["coverage"]["withheld"]
    denied = replay(w.store, as_of_utc=t_main(), universe_id=U, registry=licensed_registry(permit=False))
    assert denied["validity"] == "RIGHTS_BLOCKED" and denied["records"] == []
    unknown = replay(w.store, as_of_utc=t_main(), universe_id=U)                     # the default registry grants nothing
    assert unknown["validity"] == "RIGHTS_BLOCKED" and unknown["records"] == []


def test_an_approximate_calendar_keeps_even_licensed_data_out_of_empirical_use(tmp_path):
    from tests.test_archive_p15 import licensed_registry
    registry = licensed_registry()
    w = standard_world(tmp_path, calendar_basis="SYNTHETIC_WEEKDAY_ONLY", licensed=registry)
    res = replay(w.store, as_of_utc=t_main(), universe_id=U, registry=registry)
    assert res["validity"] == "SYNTHETIC_FIXTURE_ONLY" and res["empirical_use"].startswith("BLOCKED") and res["calendar"]["holidays_verified"] is False


def test_a_corrupt_dataset_makes_the_replay_archive_corrupt_not_partly_used(tmp_path):
    import gzip
    from app.research.archive_contracts import decompress
    w = standard_world(tmp_path)
    ds = w.store.datasets(kind="PRICE_BARS")[0]
    part = sorted((w.root / "partitions" / ds["dataset_id"]).glob("*.ndjson.gz"))[0]
    part.write_bytes(gzip.compress(decompress(part.read_bytes()).replace(b"1000.0", b"2000.0", 1)))
    res = run(w)
    assert res["validity"] == "ARCHIVE_CORRUPT" and res["records"] == [] and res["coverage"]["withheld"][0]["reason"] == "ARCHIVE_CORRUPT"


def test_a_rolled_back_dataset_disappears_from_replays_made_after_it_but_not_before(tmp_path):
    w = standard_world(tmp_path)
    before = w.clock.now
    w.clock.now = before + timedelta(days=2)
    w.store.rollback(w.store.datasets(kind="BENCHMARK_BARS")[0]["dataset_id"], "bad vintage")
    now = run(w)
    assert now["validity"] == "UNREPRODUCIBLE" and {"kind": "BENCHMARK_BARS", "reason": "WITHDRAWN_DATASET"} in now["gaps"] and now["records"] == [] and now["coverage"]["withdrawn"][0]["reason"] == "ROLLED_BACK"
    then = replay(w.store, as_of_utc=t_main(), universe_id=U, archive_as_of=before)
    assert then["validity"] == "UNREPRODUCIBLE" and then["records"] == []                # withdrawn data is never served, whatever archive time is asked for, and its absence is never silent


def test_conflicting_vintages_in_two_datasets_fail_closed(tmp_path):
    w = standard_world(tmp_path)
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    clash = B.bar_records([bar(lid("AAA"), 10, 5.0)])                                 # same record_key as the existing bar, different content
    w.commit("PRICE_BARS", clash, "clash")
    res = run(w)
    assert res["validity"] == "UNREPRODUCIBLE" and res["gaps"] == [{"kind": "PRICE_BARS", "reason": "ARCHIVE_CONFLICT"}] and res["records"] == []


# ---------------------------------------------------------------- boundaries, retroactive corrections, identity conflicts, differential fuzz
def test_delisting_and_ipo_boundaries_are_exact(tmp_path):
    w = standard_world(tmp_path)
    def ids(k):
        return {m["listing_id"] for m in universe_at(w.store, as_of_utc=after_close(k), universe_id=U, archive_as_of=None)["universe"]["listings"]}
    assert lid("EARLY") in ids(349) and lid("EARLY") not in ids(350)                    # valid_to is exclusive: gone on the delisting session itself
    assert lid("IPO") not in ids(369) and lid("IPO") in ids(370)


def test_a_retroactive_correction_changes_replays_only_after_it_was_known(tmp_path):
    w = standard_world(tmp_path)
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    original = next(r for r in w.store.load_records(w.store.datasets(kind="UNIVERSE_MEMBERSHIP")[0]["dataset_id"]) if r["listing_id"] == lid("AAA"))
    corrected = dict(original, record_key=original["record_key"] + "|corr", valid_to=DAYS[200].isoformat(), known_at=iso_instant(after_close(D + 5)), supersedes=original["record_key"], revision_id="rev_corr")
    w.commit("UNIVERSE_MEMBERSHIP", [corrected], "members-correction", universe_id=U)
    def has_aaa(t):
        return lid("AAA") in {m["listing_id"] for m in universe_at(w.store, as_of_utc=t, universe_id=U, archive_as_of=None)["universe"]["listings"]}
    assert has_aaa(t_main())                                                           # the correction was not known yet: the old assertion stands
    assert not has_aaa(after_close(D + 6))                                             # known now: AAA left the universe on session 200 (retroactively)
    assert has_aaa(after_close(150))                                                   # and it was a member before then, as it always was


def test_overlapping_aliases_make_symbol_identity_unreproducible_not_guessed(tmp_path):
    w = standard_world(tmp_path)
    w.clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    dup = [{"record_key": "ALIAS|nse|AAA|dup", "record_type": "ALIAS", "provider": "nse", "code": "AAA", "listing_id": lid("BBB"), "valid_from": DAYS[0].isoformat(), "valid_to": None, "source_id": "synthetic_fixture",
            "known_at": "2023-12-01T00:00:00Z"}]
    w.commit("SECURITY_MASTER", dup, "master-dup")
    res = run(w)
    assert res["validity"] == "UNREPRODUCIBLE" and res["gaps"] == [{"kind": "SECURITY_MASTER", "reason": "IDENTITY_CONFLICT"}] and res["records"] == []


def test_the_point_in_time_universe_matches_a_brute_force_oracle_on_random_histories():
    import random
    from datetime import date as d
    from app.research.asof import ArchiveView, pit_universe
    rng = random.Random(15)
    base = d(2024, 1, 1)
    for trial in range(300):
        rows, truth_events = [], []
        for n in range(rng.randint(1, 6)):
            listing = f"l{n}"
            start = rng.randint(0, 40)
            end = None if rng.random() < .5 else start + rng.randint(1, 40)
            known = rng.randint(0, 60)
            key = f"a{trial}-{n}-0"
            rows.append({"record_key": key, "universe_id": "U", "revision_id": "r0", "listing_id": listing, "issuer_id": "i", "instrument_id": "n", "valid_from": d.fromordinal(base.toordinal() + start).isoformat(),
                         "valid_to": None if end is None else d.fromordinal(base.toordinal() + end).isoformat(), "known_at": iso_instant(datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=known)),
                         "identity_state": "VERIFIED", "supersedes": None})
            history = [(known, start, end)]
            if rng.random() < .5:                                                      # a later-known correction of the validity interval
                known2 = known + rng.randint(1, 30)
                start2, end2 = rng.randint(0, 40), (None if rng.random() < .4 else rng.randint(41, 90))
                rows.append(dict(rows[-1], record_key=f"a{trial}-{n}-1", valid_from=d.fromordinal(base.toordinal() + start2).isoformat(), valid_to=None if end2 is None else d.fromordinal(base.toordinal() + end2).isoformat(),
                                 known_at=iso_instant(datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=known2)), supersedes=key))
                history.append((known2, start2, end2))
            truth_events.append((listing, history))
        view = ArchiveView(records={"UNIVERSE_MEMBERSHIP": rows})
        for _ in range(5):
            t_day, s_day = rng.randint(0, 120), rng.randint(0, 100)
            t = datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=t_day, hours=12)
            session = d.fromordinal(base.toordinal() + s_day)
            expected = set()
            for listing, history in truth_events:
                known = [h for h in history if h[0] <= t_day]                         # what had been learned by t (known at noon on its day)
                if not known:
                    continue
                _, start, end = max(known, key=lambda h: h[0])                        # the latest knowledge wins
                if start <= s_day and (end is None or s_day < end):
                    expected.add(listing)
            got = {m["listing_id"] for m in pit_universe(view, "U", t, session, None)["listings"]}
            assert got == expected, (trial, t_day, s_day)
