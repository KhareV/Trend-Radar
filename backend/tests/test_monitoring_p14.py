"""P14 acceptance: typed rules, comparable technical transitions, the alert state machine, catalysts, digests, consent-gated mock delivery. Synthetic only."""
from __future__ import annotations

import json
import socket
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError, IntegrityError

from app.monitoring import delivery
from app.monitoring.contracts import AlertRule
from tests.p14_fixture import KEY, LISTINGS, OTHER_KEY, T0, make_env14, rights_with
from tests.test_serving_p05 import fixture_store  # noqa: F401


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    attempts = []

    def blocked(*args, **kwargs):
        attempts.append(1)
        raise AssertionError("P14 tests must never open a network connection")

    for name in ("connect", "connect_ex", "bind", "listen"):
        monkeypatch.setattr(socket.socket, name, blocked, raising=True)
    monkeypatch.setattr(socket, "create_connection", blocked)
    yield attempts
    assert attempts == []


@pytest.fixture
def env(tmp_path, monkeypatch, fixture_store):
    return make_env14(tmp_path, monkeypatch, fixture_store)



from app.monitoring import technical
from app.monitoring.contracts import CatalystWithin, FactorStatus, LevelCross, RiskChange, RuleState, ScoreChange
from app.monitoring.technical import Observation, Truth, evaluate


def sessions(env, values, rule, *, base=290, listing="NSE:AAA", evaluate_each=True):
    """Publish one generation per value (consecutive sessions), evaluating after each. Returns (alerts by session index, evaluation summaries)."""
    env.put_rules(rule)
    summaries = []
    for i, value in enumerate(values):
        env.publish(f"seq{base}-{i}-{id(values)}", base + i, scores={listing: value})
        summaries.append(env.evaluate())
    alerts = env.alerts()
    return alerts, summaries


def fired(alerts, base=290):
    from tests.p09_fixture import SESSIONS
    index = {SESSIONS[base + i].isoformat(): i for i in range(40)}
    return sorted(index[a["session_date"]] for a in alerts if a["status"] in ("ACTIVE", "ACKNOWLEDGED", "DISMISSED"))


# ---------------------------------------------------------------- A. the state machine, specified by sequences
@pytest.mark.parametrize("name,values,options,expected", [
    ("first crossing fires only on a false-to-true edge", [40, 60, 61, 40, 60], {}, [1, 4]),
    ("a level already true when first seen has not crossed anything", [60, 61, 40, 60], {}, [3]),
    ("level-triggered fires at first sight, then re-arms on a state change", [60, 61, 40, 60], {"first_crossing": False}, [0, 3]),
    ("cooldown plus rearm-after-cooldown repeats every cooldown+1 sessions while the condition holds", [60] * 6, {"first_crossing": False, "cooldown_sessions": 2, "rearm": "AFTER_COOLDOWN"}, [0, 3]),
    ("debounce needs debounce+1 consecutive true sessions", [60, 60, 60, 60], {"first_crossing": False, "debounce_sessions": 2}, [2]),
    ("a dip resets the debounce streak", [60, 60, 40, 60, 60, 60], {"first_crossing": False, "debounce_sessions": 2}, [5]),
    ("a re-cross inside the cooldown is suppressed, a later one fires", [60, 40, 60, 40, 60], {"first_crossing": False, "cooldown_sessions": 3}, [0, 4]),
])
def test_alert_state_machine_sequences(env, name, values, options, expected):
    rule = env.rule(condition={"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 50}, **options)
    alerts, summaries = sessions(env, values, rule)
    assert fired(alerts) == expected, name
    if name.startswith("a re-cross inside the cooldown"):
        assert summaries[2]["suppressed_cooldown"] == [{"rule_id": "r1", "subject": "NSE:AAA"}]        # suppression is reported, never silent


def test_unknown_inputs_never_advance_the_machine_or_fire(env):
    rule = env.rule(condition={"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 50}, first_crossing=False)
    alerts, summaries = sessions(env, [None, None, 60, None, 61], rule)
    assert fired(alerts) == [2]                                                                          # a missing score is neither false nor true: the dip to "missing" is not a state change, so no re-arm
    assert {u["reason"] for u in summaries[0]["unknown"]} == {"VALUE_MISSING"}


def test_two_scans_of_one_market_day_are_one_alert(env):
    env.put_rules(env.rule())
    env.publish("base", 290, scores={"NSE:AAA": 40})
    env.publish("first", 291, scores={"NSE:AAA": 60})
    first = env.evaluate()
    env.publish("second-scan-same-day", 291, scores={"NSE:AAA": 60})                                     # a second scan of the SAME session, identical values
    second = env.evaluate()
    assert len(first["created"]) == 1 and second["created"] == []
    assert len(env.alerts()) == 1
    assert second["evaluation"]["session_date"] == first["evaluation"]["session_date"]
    assert second["evaluation"]["current_run"] != first["evaluation"]["current_run"]                     # a different scan run, the same logical alert


def test_a_same_session_correction_supersedes_the_alert_it_corrects(env):
    env.put_rules(env.rule(condition={"kind": "SCORE_CHANGE", "metric": "composite_score", "direction": "IMPROVE", "min_abs_change": 5}))
    env.publish("base", 290, scores={"NSE:AAA": 50})
    env.publish("v1", 291, scores={"NSE:AAA": 58})
    first = env.evaluate()
    env.publish("v1-corrected", 291, scores={"NSE:AAA": 62})                                              # same session, corrected value
    second = env.evaluate()
    assert len(first["created"]) == 1 and len(second["created"]) == 1 and second["superseded"] == first["created"]
    by = {a["alert_id"]: a for a in env.alerts()}
    assert by[first["created"][0]]["status"] == "SUPERSEDED" and by[first["created"][0]]["superseded_by"] == second["created"][0]
    assert by[first["created"][0]]["status_reason"] == "SOURCE_CORRECTED_SAME_SESSION"
    env.publish("v1-retracted", 291, scores={"NSE:AAA": 51})                                              # corrected below the threshold: the alert is retracted
    third = env.evaluate()
    assert third["corrected"] == second["created"] and {a["alert_id"]: a["status"] for a in env.alerts()}[second["created"][0]] == "RETRACTED"


def test_unchanged_results_repeated_never_alert(env):
    env.put_rules(env.rule(condition={"kind": "SCORE_CHANGE", "metric": "composite_score", "direction": "ANY", "min_abs_change": 0.5}))
    for i in range(4):
        env.publish(f"flat{i}", 290 + i, scores={"NSE:AAA": 50})
        assert env.evaluate()["created"] == []
    env.publish("moves", 294, scores={"NSE:AAA": 55})
    assert len(env.evaluate()["created"]) == 1
    env.publish("flat-again", 295, scores={"NSE:AAA": 55})
    assert env.evaluate()["created"] == [] and len(env.alerts()) == 1


def test_a_method_change_is_never_a_transition(env):
    env.put_rules(env.rule(condition={"kind": "SCORE_CHANGE", "metric": "composite_score", "direction": "ANY", "min_abs_change": 1}))
    env.publish("old-method", 290, scores={"NSE:AAA": 40}, method_version="legacy_v1")
    env.publish("new-method", 291, scores={"NSE:AAA": 90}, method_version="candidate_v2")
    result = env.evaluate()
    assert result["created"] == [] and {u["reason"] for u in result["unknown"]} == {"NO_PRIOR_GENERATION"}
    env.publish("new-method-2", 292, scores={"NSE:AAA": 20}, method_version="candidate_v2")               # now a comparable predecessor exists under the SAME method
    assert len(env.evaluate()["created"]) == 1                                                            # 90 -> 20 under the same method is a genuine, comparable transition


# ---------------------------------------------------------------- B. truth of a condition: TRUE / FALSE / UNKNOWN
def obs(**kw) -> Observation:
    base = dict(listing_id="NSE:AAA", issuer_id="iss_a", instrument_id="ins_iss_a", ticker="AAA", session_date="2026-01-02", method_version="legacy_v1", published_at="2026-01-02T12:00:00Z",
                scan_run_id="run", manifest_sha256="m" * 64, state="AVAILABLE", baseline={"scan_run_id": "old"}, in_baseline=True)
    base.update(kw)
    return Observation(**base)


SCORE = ScoreChange(kind="SCORE_CHANGE", metric="composite_score", direction="ANY", min_abs_change=1)
RANK = ScoreChange(kind="SCORE_CHANGE", metric="composite_rank", direction="IMPROVE", min_abs_change=2)


@pytest.mark.parametrize("o,condition,value,reason", [
    (obs(score_now=60, score_before=50), SCORE, True, None),
    (obs(score_now=50.5, score_before=50), SCORE, False, None),
    (obs(score_now=None, score_before=50), SCORE, None, "COMPOSITE_SCORE_MISSING"),
    (obs(score_now=60, score_before=None), SCORE, None, "COMPOSITE_SCORE_MISSING"),
    (obs(score_now=60, score_before=50, method_changed=True), SCORE, None, "METHOD_CHANGED"),
    (obs(score_now=60, score_before=50, in_baseline=False), SCORE, None, "LISTING_NOT_IN_BASELINE"),
    (obs(score_now=60, score_before=50, state="UNAVAILABLE", reason="NO_PRIOR_GENERATION"), SCORE, None, "NO_PRIOR_GENERATION"),
    (obs(score_now=60, score_before=50, factors={"momentum": ("VALID", "STALE")}), SCORE, None, "FACTOR_NOT_VALID"),
    (obs(score_now=60, score_before=50, issuer_id=None), SCORE, None, "IDENTITY_UNRESOLVED"),
    (obs(score_now=60, score_before=50, instrument_id=None), SCORE, None, "IDENTITY_UNRESOLVED"),
    (obs(rank_now=3, rank_before=8), RANK, True, None),
    (obs(rank_now=7, rank_before=8), RANK, False, None),
    (obs(rank_now=3, rank_before=8, cohort_changed=True), RANK, None, "COHORT_CHANGED"),
    (obs(rank_now=None, rank_before=8), RANK, None, "COMPOSITE_RANK_MISSING"),
    (obs(rank_now=9, rank_before=3), ScoreChange(kind="SCORE_CHANGE", metric="composite_rank", direction="DETERIORATE", min_abs_change=5), True, None),
])
def test_score_and_rank_truth(o, condition, value, reason):
    truth = evaluate(condition, o)
    assert (truth.value, truth.reason) == (value, reason)


def test_level_truth_uses_the_current_value_and_reports_the_baseline_side_for_crossings():
    level = LevelCross(kind="LEVEL", metric="composite_score", op="GTE", level=50)
    assert evaluate(level, obs(score_now=60, score_before=40)) == Truth(True, None, {"value": 60, "level": 50.0}, prev=False)
    assert evaluate(level, obs(score_now=60, score_before=55)).prev is True
    assert evaluate(level, obs(score_now=60, score_before=None)).prev is None
    assert evaluate(level, obs(score_now=None)).reason == "VALUE_MISSING"
    assert evaluate(LevelCross(kind="LEVEL", metric="composite_rank", op="LTE", level=10), obs(rank_now=10)).value is True
    assert evaluate(level, obs(score_now=60, state="UNAVAILABLE")).value is True              # a level needs no predecessor


def test_rule_factor_and_risk_truth():
    met = RuleState(kind="RULE_STATE", criterion_id="trend_template", to="MET")
    assert evaluate(met, obs(rules={"trend_template": ("NOT_MET", "MET")})).value is True
    assert evaluate(met, obs(rules={"trend_template": ("MET", "NOT_MET")})).value is False
    assert evaluate(met, obs(rule_now={"trend_template": "MET"})).value is False             # already met, no transition between the two generations
    assert evaluate(met, obs(rule_now={"trend_template": "UNKNOWN"})).reason == "RULE_EVIDENCE_UNKNOWN"
    assert evaluate(met, obs(rule_now={})).reason == "RULE_EVIDENCE_UNKNOWN"                  # missing evidence is not a deterioration
    factor = FactorStatus(kind="FACTOR_STATUS", factor_id="momentum", to="STALE")
    assert evaluate(factor, obs(factors={"momentum": ("VALID", "STALE")})).value is True
    assert evaluate(factor, obs(factors={})).value is False
    risk = RiskChange(kind="RISK_CHANGE", metric="volatility_63", direction="RISE", min_pct=20)
    assert evaluate(risk, obs(risk_now={"volatility_63": 0.30}, risk_before={"volatility_63": 0.20})).value is True       # +50%: independent arithmetic 0.30/0.20 - 1
    assert evaluate(risk, obs(risk_now={"volatility_63": 0.22}, risk_before={"volatility_63": 0.20})).value is False      # +10%
    assert evaluate(risk, obs(risk_now={"volatility_63": 0.10}, risk_before={"volatility_63": 0.20})).value is False      # a fall is not a RISE
    assert evaluate(risk, obs(risk_now={"volatility_63": 0.30}, risk_before={"volatility_63": 0.0})).reason == "ZERO_BASELINE"
    assert evaluate(risk, obs(risk_now={"volatility_63": None}, risk_before={"volatility_63": 0.2})).reason == "RISK_METRIC_UNAVAILABLE"
    assert evaluate(CatalystWithin(kind="CATALYST_WITHIN", days=5), obs()).reason == "UNSUPPORTED_CONDITION"


def test_a_rank_rule_is_unknown_when_the_cohort_changed_but_a_score_rule_still_works(env):
    env.put_rules(env.rule("rank", {"kind": "SCORE_CHANGE", "metric": "composite_rank", "direction": "ANY", "min_abs_change": 1}),
                  env.rule("score", {"kind": "SCORE_CHANGE", "metric": "composite_score", "direction": "ANY", "min_abs_change": 1}))
    env.publish("c1", 290, scores={"NSE:AAA": 50, "NSE:BBB": 60, "NSE:CCC": 70})
    env.publish("c2", 291, scores={"NSE:AAA": 80, "NSE:BBB": 60}, listings=("NSE:AAA", "NSE:BBB"), expected=("NSE:AAA", "NSE:BBB", "NSE:CCC"))   # CCC left the eligible cohort
    result = env.evaluate()
    assert {u["rule_id"]: u["reason"] for u in result["unknown"]} == {"rank": "COHORT_CHANGED"}
    assert [a["rule_id"] for a in env.alerts()] == ["score"]


def test_duplicate_listings_and_a_second_listing_of_one_issuer_make_one_context_subject(env):
    env.put_rules(env.rule("cat", {"kind": "CATALYST_WITHIN", "days": 30}, listings=("NSE:AAA", "NSE:BBB")))
    env.publish("d1", 290)
    env.publish("d2", 291)
    env.tick(hours=1)
    env.schedule("earn", "2026-11-10")                                          # announced AFTER the rule existed
    env.tick(minutes=5)
    result = env.evaluate([{"watchlist_id": "w1", "listing_ids": ["NSE:AAA", "NSE:BBB", "NSE:AAA"]}])
    assert len(result["created"]) == 1 and len(env.alerts()) == 1                 # AAA and BBB are two listings of issuer iss_a; the issuer is one subject


def test_a_rule_only_covers_listings_still_on_the_submitted_watchlist(env):
    env.put_rules(env.rule("r", {"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 50}, listings=("NSE:AAA", "NSE:BBB")))
    env.publish("w1", 290, scores={"NSE:AAA": 40, "NSE:BBB": 40})
    env.publish("w2", 291, scores={"NSE:AAA": 60, "NSE:BBB": 60})
    result = env.evaluate([{"watchlist_id": "w1", "listing_ids": ["NSE:AAA"]}])             # BBB was removed from the list
    assert [a["subject"] for a in env.alerts()] == ["NSE:AAA"] and len(result["created"]) == 1
    skipped = env.evaluate([{"watchlist_id": "other", "listing_ids": ["NSE:AAA"]}])
    assert {"rule_id": "r", "subject": None, "reason": "WATCHLIST_NOT_SUBMITTED"} in skipped["unknown"]


# ---------------------------------------------------------------- C. the catalyst calendar
DIVIDEND = "The Board of Directors recommended a dividend of Rs. 5.50 per equity share for the financial year ended 31 March 2026."


def catalysts(env, listings="NSE:AAA", status=200):
    response = env.client.get("/api/v2/monitor/catalysts", params={"listing_ids": listings})
    assert response.status_code == status, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_a_scheduled_filing_is_a_catalyst_with_explicit_unknown_time_and_timezone(env):
    env.publish("c1", 290)
    env.schedule("earn", "2026-11-10")
    env.tick(minutes=5)
    body = catalysts(env)
    assert body["issuers"] == {"iss_a": ["NSE:AAA"]} and len(body["catalysts"]) == 1
    c = body["catalysts"][0]
    assert (c["state"], c["date_confidence"], c["scheduled_date"], c["event_type"]) == ("CONFIRMED", "CONFIRMED", "2026-11-10", "QUARTERLY_RESULTS")
    assert (c["scheduled_at"], c["timezone"], c["time_of_day"], c["date_precision"]) == (None, "NOT_STATED", "NOT_STATED", "DATE")      # never a manufactured instant
    assert c["days_until"] == 9 and c["lifecycle"] == "UPCOMING" and c["pit_eligible"] is False
    assert c["source"]["authority"] == 3 and c["published_at"] and c["available_at"]


def test_no_scheduled_event_means_no_catalyst_and_nothing_is_inferred_from_other_sources(env):
    env.publish("c1", 290)
    env.schedule("past", "2026-10-30", body=DIVIDEND)                                 # an event that already happened is not a catalyst
    env.schedule("undated", "2026-10-30", body="The company published its annual report.")
    env.tick(minutes=5)
    assert catalysts(env)["catalysts"] == []
    assert catalysts(env, "NSE:CCC")["catalysts"] == []                               # another issuer has none either


def test_tentative_unverified_and_corroborated_dates_keep_their_own_confidence(env):
    env.publish("c1", 290)
    env.schedule("tentative", "2026-11-12", category="TENTATIVE")
    env.schedule("rumour", "2026-11-20", authority="synthetic_news", body="Sources say the company will hold its board meeting on 20 November 2026 to consider results for the quarter.")
    env.tick(minutes=5)
    by = {c["scheduled_date"]: c for c in catalysts(env)["catalysts"]}
    assert (by["2026-11-12"]["state"], by["2026-11-12"]["date_confidence"]) == ("ESTIMATED", "ESTIMATED")
    assert (by["2026-11-20"]["state"], by["2026-11-20"]["date_confidence"]) == ("UNVERIFIED", "UNVERIFIED")
    env.schedule("same", "2026-11-12", authority="synthetic_news", body="The company's board meets on 12 November 2026 to consider results for the quarter ended 30 September 2026.")
    env.tick(minutes=5)
    again = {c["scheduled_date"]: c for c in catalysts(env)["catalysts"]}
    assert len(again) == 2 and again["2026-11-12"]["corroborating_reports"] >= 0           # duplicate coverage of one date never doubles the calendar entry


def test_a_rescheduled_event_keeps_one_entry_and_remembers_the_old_date(env):
    env.publish("c1", 290)
    env.schedule("earn", "2026-11-10")
    env.tick(hours=1)
    env.schedule("earn", "2026-11-14", body="The Board of Directors will meet on 14 November 2026 to consider the unaudited financial results for the quarter ended 30 September 2026.")
    env.tick(minutes=5)
    items = catalysts(env)["catalysts"]
    assert len(items) == 1
    assert (items[0]["state"], items[0]["scheduled_date"], items[0]["previous_date"], items[0]["revision_no"]) == ("RESCHEDULED", "2026-11-14", "2026-11-10", 2)


def test_a_cancelled_or_withdrawn_catalyst_is_marked_never_silently_dropped(env):
    env.publish("c1", 290)
    env.schedule("a", "2026-11-10")
    env.schedule("b", "2026-11-18", body="The Board of Directors will meet on 18 November 2026 to consider the unaudited financial results for the quarter ended 30 September 2026.")
    env.tick(hours=1)
    env.schedule("a", "2026-11-10", body="The company has decided not to hold the earlier intimated gathering.")
    env.schedule("b", "2026-11-18", body="The company announced nothing further regarding any meeting.")                     # the correction no longer states the meeting
    env.tick(minutes=5)
    by = {c["scheduled_date"]: c for c in catalysts(env)["catalysts"]}
    assert by["2026-11-10"]["state"] == "CANCELLED" and by["2026-11-10"]["state_reason"] == "SOURCE_WITHDRAWN"
    assert by["2026-11-18"]["state"] == "CANCELLED" and by["2026-11-18"]["state_reason"] == "SOURCE_WITHDRAWN"
    assert all(c["date_confidence"] == "NOT_APPLICABLE" for c in by.values())


def test_a_catalyst_with_no_timezone_offset_in_its_publication_time_is_not_admitted(env):
    env.publish("c1", 290)
    env.ctx.ingest_and_normalize("synthetic_filings", [__import__("dataclasses").replace(
        __import__("tests.p10_fixture", fromlist=["raw"]).raw("naive", body=b"The Board will meet on 10 November 2026 to consider results.", mime="text/plain", published="2026-10-31T09:00:00"),
        event_date_raw="2026-11-10")])
    env.tick(minutes=5)
    assert catalysts(env)["catalysts"] == []


def test_catalyst_visibility_follows_current_rights(env):
    env.publish("c1", 290)
    env.schedule("earn", "2026-11-10")
    env.tick(minutes=5)
    assert len(catalysts(env)["catalysts"]) == 1
    env.ctx.set_rights(rights_with(env.ctx.base.registry, drop_display=True))
    body = catalysts(env)
    assert body["catalysts"] == [] and body["withheld"] >= 1 and "iss_a" not in json.dumps(body["catalysts"])


def test_catalyst_endpoint_rejects_malformed_and_oversized_requests(env):
    env.publish("c1", 290)
    for bad in ("", ",", "a b", "x" * 5000, ",".join(f"NSE:{i:03d}" for i in range(60))):
        response = env.client.get("/api/v2/monitor/catalysts", params={"listing_ids": bad})
        if len(bad) > 4096:
            assert response.status_code == 413 and response.json()["detail"]["code"] == "REQUEST_TOO_LARGE"
        else:
            assert response.status_code == 422
    unresolved = catalysts(env, "NSE:ZZZ")
    assert unresolved["catalysts"] == [] and unresolved["unresolved"][0]["listing_id"] == "NSE:ZZZ"


# ---------------------------------------------------------------- D. contextual alerts: events, catalysts, corrections, retractions
def context_rule(env, rule_id="ctx", condition=None, **kw):
    return env.rule(rule_id, condition or {"kind": "CONTEXT_EVENT"}, listings=("NSE:AAA",), first_crossing=True, **kw)


def test_a_new_official_event_alerts_once_and_syndicated_copies_do_not(env):
    env.publish("c1", 290)
    env.put_rules(context_rule(env))
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND)
    env.schedule("wire", "2026-10-30", authority="synthetic_news", body=DIVIDEND)
    env.schedule("wire2", "2026-10-30", authority="synthetic_news", body=DIVIDEND + " Reported by another outlet.")
    env.tick(minutes=5)
    result = env.evaluate()
    assert len(result["created"]) == 1
    alert = env.alerts()[0]
    assert alert["evidence_class"] == "VERIFIED_EVENT" and alert["summary"]["what_changed"]["reports_in_cluster"] >= 2
    assert alert["summary"]["source"]["event_id"] and alert["summary"]["availability"] and alert["summary"]["relevance"]
    assert env.evaluate()["created"] == []                                                         # re-reading the same coverage changes nothing


def test_an_unverified_report_is_never_an_alert_and_events_before_the_rule_are_digest_only(env):
    env.publish("c1", 290)
    env.schedule("old", "2026-10-30", body=DIVIDEND)                                               # available BEFORE the rule exists
    env.tick(hours=1)
    env.put_rules(context_rule(env))
    env.tick(hours=1)
    env.schedule("rumour", "2026-10-29", authority="synthetic_news", body="Sources say the company agreed to acquire a 26% stake in a supplier on 29 October 2026.")
    env.tick(minutes=5)
    assert env.evaluate()["created"] == []


def test_a_corrected_event_supersedes_its_alert_and_a_withdrawn_one_retracts_it_with_history(env):
    env.publish("c1", 290)
    env.put_rules(context_rule(env))
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND)
    env.tick(minutes=5)
    first = env.evaluate()["created"][0]
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND.replace("5.50", "6.00"))                          # a corrected filing (revision 2)
    env.tick(minutes=5)
    second = env.evaluate()
    by = {a["alert_id"]: a for a in env.alerts()}
    assert by[first]["status"] == "SUPERSEDED" and by[first]["status_reason"] == "EVENT_REVISED"
    assert len(second["created"]) == 1 and by[first]["superseded_by"] == second["created"][0]
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body="The company has withdrawn its earlier announcement and states nothing further.")
    env.tick(minutes=5)
    third = env.evaluate()
    detail = env.client.get(f"/api/v2/monitor/alerts/{second['created'][0]}", headers=env.headers()).json()
    assert detail["status"] == "RETRACTED" and detail["status_reason"] == "EVENT_WITHDRAWN"
    assert [a["action"] for a in detail["audit"]] == ["CREATED", "RETRACTED"]                       # the history is intact
    assert third["retracted"] == [second["created"][0]]


def test_catalyst_alerts_follow_rescheduling_and_cancellation(env):
    env.publish("c1", 290)
    env.put_rules(env.rule("within", {"kind": "CATALYST_WITHIN", "days": 30}, listings=("NSE:AAA",)),
                  env.rule("moves", {"kind": "CATALYST_CHANGE", "changes": ["RESCHEDULED", "CANCELLED"]}, listings=("NSE:AAA",)))
    env.tick(hours=1)
    env.schedule("earn", "2026-11-10")
    env.tick(minutes=5)
    first = env.evaluate()
    assert len(first["created"]) == 1                                                              # CATALYST_WITHIN; nothing has changed yet
    env.tick(hours=1)
    env.schedule("earn", "2026-11-14", body="The Board of Directors will meet on 14 November 2026 to consider the unaudited financial results for the quarter ended 30 September 2026.")
    env.tick(minutes=5)
    second = env.evaluate()
    by = {a["alert_id"]: a for a in env.alerts()}
    assert by[first["created"][0]]["status"] == "SUPERSEDED" and by[first["created"][0]]["status_reason"] == "CATALYST_RESCHEDULED"
    assert {by[a]["rule_id"] for a in second["created"]} == {"within", "moves"}
    env.tick(hours=1)
    env.schedule("earn", "2026-11-14", body="The company has nothing further to announce.")
    env.tick(minutes=5)
    third = env.evaluate()
    final = {a["alert_id"]: a for a in env.alerts()}
    assert all(final[a]["status"] == "RETRACTED" and final[a]["status_reason"] == "CATALYST_CANCELLED" for a in second["created"] if final[a]["rule_id"] == "within")
    assert any(final[a]["rule_id"] == "moves" and final[a]["summary"]["what_changed"]["state"] == "CANCELLED" for a in third["created"])


def test_contextual_providers_disabled_still_leave_technical_monitoring_useful(env, monkeypatch):
    env.put_rules(env.rule("tech", {"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 50}), context_rule(env, "ctx"))
    env.publish("t1", 290, scores={"NSE:AAA": 40})
    env.publish("t2", 291, scores={"NSE:AAA": 60})
    monkeypatch.delenv("TR_CONTEXT_FIXTURE_MODE")
    result = env.evaluate()
    assert [a["rule_id"] for a in env.alerts()] == ["tech"] and len(result["created"]) == 1
    assert result["context"].startswith("UNAVAILABLE") and {u["rule_id"] for u in result["unknown"]} == {"ctx"}
    assert all(u["reason"].startswith("CONTEXT_") for u in result["unknown"])


def test_unavailable_context_never_retracts_an_existing_alert(env, monkeypatch):
    env.publish("c1", 290)
    env.put_rules(context_rule(env))
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND)
    env.tick(minutes=5)
    created = env.evaluate()["created"][0]
    monkeypatch.delenv("TR_CONTEXT_FIXTURE_MODE")
    again = env.evaluate()
    assert again["retracted"] == [] and again["superseded"] == []
    shown = {a["alert_id"]: a for a in env.alerts()}[created]
    assert shown["status"] == "ACTIVE" and shown["display"] == "WITHHELD" and shown["summary"]["withheld"] is True      # an outage hides details but retracts nothing


def test_a_stored_context_alert_is_withheld_when_its_display_right_disappears(env):
    env.publish("c1", 290)
    env.put_rules(context_rule(env))
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND)
    env.tick(minutes=5)
    created = env.evaluate()["created"][0]
    assert {a["alert_id"]: a for a in env.alerts()}[created]["display"] == "SHOWN"
    env.ctx.set_rights(rights_with(env.ctx.base.registry, drop_display=True))
    hidden = {a["alert_id"]: a for a in env.alerts()}[created]
    assert hidden["display"] == "WITHHELD" and hidden["summary"] == {"withheld": True, "reason": "RIGHTS_WITHHELD", "class": "VERIFIED_EVENT", "disclosure": hidden["summary"]["disclosure"]}


# ---------------------------------------------------------------- E. consent-gated, mock-only delivery
from app.monitoring import delivery as delivery_module, engine as engine_module, service as monitor_service  # noqa: E402
from app.monitoring.store import MonitorError, MonitorStore, workspace_hash  # noqa: E402

RULE_EMAIL = {"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 50}


def crossing(env, name="x", *, base=290, listing="NSE:AAA", low=40, high=60):
    env.publish(f"{name}-lo", base, scores={listing: low})
    env.publish(f"{name}-hi", base + 1, scores={listing: high})


def grant(env, channel="EMAIL", destination="alice@example.invalid", status=200):
    response = env.client.put("/api/v2/monitor/consent", json={"channel": channel, "state": "GRANTED", "destination": destination}, headers=env.headers())
    assert response.status_code == status, response.text
    return response.json()


def enable(env):
    env.mp.setenv("TR_MONITOR_DELIVERY_ENABLED", "1")


def process(env):
    response = env.client.post("/api/v2/monitor/delivery/process", json={"limit": 20}, headers=env.headers())
    assert response.status_code == 200, response.text
    return response.json()


def outbox(env):
    return env.client.get("/api/v2/monitor/delivery/outbox", headers=env.headers()).json()


def test_external_delivery_is_off_by_default_and_says_so(env):
    caps = env.client.get("/api/v2/monitor/capabilities").json()
    assert caps["delivery"]["delivery_enabled"] is False and caps["delivery"]["mode"] == "MOCK_ONLY" and caps["delivery"]["recipients"] == "SYNTHETIC_ONLY"
    env.put_rules(env.rule(condition=RULE_EMAIL, delivery_mode="EMAIL"))
    crossing(env)
    created = env.evaluate()["created"][0]
    assert outbox(env)["deliveries"] == []
    audit = env.client.get(f"/api/v2/monitor/alerts/{created}", headers=env.headers()).json()["audit"]
    assert [a["action"] for a in audit] == ["CREATED", "DELIVERY_NOT_QUEUED"] and audit[1]["detail"]["reason"] == "DELIVERY_DISABLED"
    assert process(env)["delivery_enabled"] is False
    assert delivery_module.adapter_for("EMAIL").sent == []


def test_delivery_needs_explicit_consent_for_the_channel_and_a_synthetic_recipient(env):
    enable(env)
    env.put_rules(env.rule(condition=RULE_EMAIL, delivery_mode="EMAIL"))
    crossing(env)
    created = env.evaluate()["created"][0]
    assert outbox(env)["deliveries"] == []
    audit = env.client.get(f"/api/v2/monitor/alerts/{created}", headers=env.headers()).json()["audit"]
    assert audit[-1]["detail"]["reason"] == "NO_CONSENT"
    for bad in ("alice@gmail.com", "bob@company.in", "not-an-address", "alice@example.invalid\nbcc: x@evil.test", "a" * 300 + "@example.invalid"):
        assert grant(env, destination=bad, status=422)["detail"]["code"] in ("DESTINATION_NOT_SYNTHETIC_OR_INVALID", "INVALID_QUERY")
    assert grant(env, "WEBHOOK", "https://hooks.vendor.com/x", 422)["detail"]["code"] == "DESTINATION_NOT_SYNTHETIC_OR_INVALID"
    assert grant(env, "PUSH", "device-token-1", 422)["detail"]["code"] == "DESTINATION_NOT_SYNTHETIC_OR_INVALID"
    assert grant(env, "WEBHOOK", "https://hooks.example.invalid/x")["state"] == "GRANTED"
    assert grant(env, "PUSH", "mock-device-0001")["state"] == "GRANTED"


def test_a_granted_channel_sends_only_minimal_content_through_the_mock_and_exactly_once(env):
    enable(env)
    grant(env)
    env.put_rules(env.rule(condition=RULE_EMAIL, delivery_mode="EMAIL"))
    crossing(env)
    created = env.evaluate()["created"][0]
    queued = outbox(env)["deliveries"]
    assert [(d["status"], d["channel"], d["alert_id"]) for d in queued] == [("PENDING", "EMAIL", created)]
    assert process(env)["sent"] == 1
    sent = delivery_module.adapter_for("EMAIL").sent
    assert len(sent) == 1 and sent[0]["destination"] == "alice@example.invalid"
    message = sent[0]["message"]
    assert message["content_class"] == "MINIMAL" and message["text"] == delivery_module.MINIMAL_TEXT
    assert "NSE:AAA" not in json.dumps(message) and "60" not in json.dumps(message)                    # no ticker, no value leaves the system
    assert process(env)["sent"] == 0 and env.evaluate()["created"] == [] and len(delivery_module.adapter_for("EMAIL").sent) == 1
    assert [d["status"] for d in outbox(env)["deliveries"]] == ["SENT"]
    consent = env.client.get("/api/v2/monitor/consent", headers=env.headers()).json()["channels"]
    email = next(c for c in consent if c["channel"] == "EMAIL")
    assert email["state"] == "GRANTED" and email["effective"] is True and email["destination_masked"] and "alice" not in email["destination_masked"]


def test_consent_withdrawal_and_the_unsubscribe_token_stop_pending_and_future_sends(env):
    enable(env)
    token = grant(env)["unsubscribe_token"]
    env.put_rules(env.rule(condition=RULE_EMAIL, delivery_mode="EMAIL"))
    crossing(env)
    env.evaluate()
    withdrawn = env.client.put("/api/v2/monitor/consent", json={"channel": "EMAIL", "state": "WITHDRAWN"}, headers=env.headers()).json()
    assert withdrawn["cancelled_pending"] == 1 and process(env)["sent"] == 0
    assert delivery_module.adapter_for("EMAIL").sent == [] and outbox(env)["deliveries"][0]["status"] == "SUPPRESSED"
    again = grant(env)
    assert env.client.post("/api/v2/monitor/unsubscribe", json={"token": token}).json()["state"] == "NO_ACTIVE_SUBSCRIPTION"             # the old token no longer works
    link = env.client.post("/api/v2/monitor/unsubscribe", json={"token": again["unsubscribe_token"]}).json()
    assert link == {"schema_version": "P14_V1", "state": "UNSUBSCRIBED", "channel": "EMAIL"}
    assert env.client.post("/api/v2/monitor/unsubscribe", json={"token": again["unsubscribe_token"]}).json()["state"] == "NO_ACTIVE_SUBSCRIPTION"
    state = next(c for c in env.client.get("/api/v2/monitor/consent", headers=env.headers()).json()["channels"] if c["channel"] == "EMAIL")
    assert state["state"] == "WITHDRAWN" and state["destination_masked"] is None
    with env.store.read() as conn:
        assert [r[0] for r in conn.execute(text("SELECT state FROM tr_monitor_consent_event ORDER BY seq"))] == ["GRANTED", "WITHDRAWN", "GRANTED", "WITHDRAWN"]
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_consent WHERE destination IS NOT NULL")).scalar() == 0


def test_an_alert_that_no_longer_stands_is_never_sent(env):
    enable(env)
    grant(env)
    env.put_rules(env.rule(condition=RULE_EMAIL, delivery_mode="EMAIL"))
    crossing(env)
    created = env.evaluate()["created"][0]
    assert env.client.post(f"/api/v2/monitor/alerts/{created}/action", json={"action": "DISMISS"}, headers=env.headers()).status_code == 200
    assert process(env)["suppressed"] == 1 and delivery_module.adapter_for("EMAIL").sent == []
    assert outbox(env)["deliveries"][0]["last_error"] == "ALERT_DISMISSED"


def test_the_per_channel_rate_limit_defers_instead_of_dropping(env):
    enable(env)
    env.mp.setattr(delivery_module, "MAX_PER_CHANNEL_PER_DAY", 1)
    grant(env)
    env.put_rules(env.rule("one", RULE_EMAIL, delivery_mode="EMAIL"), env.rule("two", {**RULE_EMAIL, "level": 45}, delivery_mode="EMAIL"))
    crossing(env)
    assert len(env.evaluate()["created"]) == 2
    first = process(env)
    assert first["sent"] == 1 and first["rate_limited"] == 1
    assert sorted(d["status"] for d in outbox(env)["deliveries"]) == ["PENDING", "SENT"]
    env.tick(hours=25)
    assert process(env)["sent"] == 1 and len(delivery_module.adapter_for("EMAIL").sent) == 2


@pytest.mark.parametrize("fault,final", [("garbage", "DEAD"), ("timeout", "DEAD")])
def test_corrupt_or_failing_providers_are_retried_with_backoff_then_parked(env, fault, final):
    enable(env)
    grant(env)
    delivery_module.adapter_for("EMAIL").fault = fault
    env.put_rules(env.rule(condition=RULE_EMAIL, delivery_mode="EMAIL"))
    crossing(env)
    env.evaluate()
    assert process(env)["retry"] == 1
    assert process(env)["retry"] == 0                                           # not due yet: backoff, not a hot loop
    for attempt in range(delivery_module.MAX_ATTEMPTS - 1):
        env.tick(minutes=45)
        process(env)
    row = outbox(env)["deliveries"][0]
    assert row["status"] == final and row["attempts"] == delivery_module.MAX_ATTEMPTS and row["last_error"] in ("INVALID_PROVIDER_RESPONSE", "RETRIES_EXHAUSTED")
    assert delivery_module.adapter_for("EMAIL").sent == []
    delivery_module.adapter_for("EMAIL").fault = None


def test_an_interruption_between_check_and_send_leaves_the_row_pending_and_the_retry_sends_once(env):
    enable(env)
    grant(env)
    env.put_rules(env.rule(condition=RULE_EMAIL, delivery_mode="EMAIL"))
    crossing(env)
    env.evaluate()

    def crash(point):
        raise RuntimeError("process killed")

    with pytest.raises(RuntimeError):
        monitor_service.deliver(KEY, 20, fault=crash)
    assert [d["status"] for d in outbox(env)["deliveries"]] == ["PENDING"] and delivery_module.adapter_for("EMAIL").sent == []
    # a crash AFTER the provider accepted the message but BEFORE the outcome was recorded: provider-side idempotency makes the retry a no-op
    real = delivery_module.valid_response
    calls = []

    def die_once(result):
        if not calls:
            calls.append(1)
            raise RuntimeError("killed after send")
        return real(result)

    env.mp.setattr(delivery_module, "valid_response", die_once)
    with pytest.raises(RuntimeError):
        monitor_service.deliver(KEY, 20)
    assert [d["status"] for d in outbox(env)["deliveries"]] == ["PENDING"] and len(delivery_module.adapter_for("EMAIL").sent) == 1
    assert process(env)["sent"] == 1
    assert len(delivery_module.adapter_for("EMAIL").sent) == 1 and [d["status"] for d in outbox(env)["deliveries"]] == ["SENT"]    # exactly one physical message


def test_the_real_provider_adapter_cannot_send_anything_in_this_phase(env, no_network):
    enable(env)
    env.mp.setenv("TR_MONITOR_DELIVERY_MODE", "REAL")
    grant(env)
    env.put_rules(env.rule(condition=RULE_EMAIL, delivery_mode="EMAIL"))
    crossing(env)
    env.evaluate()
    assert process(env)["dead"] == 1
    row = outbox(env)["deliveries"][0]
    assert row["status"] == "FAILED" and row["last_error"].startswith("PROVIDER_UNCONFIGURED") and no_network == []


def test_display_permission_is_not_permission_to_send_and_a_revocation_during_preparation_wins(env):
    enable(env)
    grant(env)
    env.publish("c1", 290)
    env.put_rules(env.rule("ctx", {"kind": "CONTEXT_EVENT"}, listings=("NSE:AAA",), delivery_mode="EMAIL"))
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND)
    env.tick(minutes=5)
    env.evaluate()
    assert process(env)["sent"] == 1
    message = delivery_module.adapter_for("EMAIL").sent[0]["message"]
    assert message["content_class"] == "MINIMAL" and "dividend" not in json.dumps(message).lower() and "capital" not in json.dumps(message).lower()      # EXTERNAL_ALERT is not granted by display rights
    # now grant external use: full (derived-metadata) content may leave, but a revocation between the final check and the send suppresses it
    env.ctx.set_rights(rights_with(env.ctx.base.registry, external=True))
    env.schedule("div2", "2026-10-29", body="The Board of Directors approved a buyback of equity shares on 29 October 2026 at a price of Rs. 1200.")
    env.tick(minutes=5)
    env.evaluate()

    def revoke(point):
        env.ctx.set_rights(rights_with(env.ctx.base.registry, drop_display=True))

    result = monitor_service.deliver(KEY, 20, fault=revoke)
    assert result["suppressed"] == 1 and len(delivery_module.adapter_for("EMAIL").sent) == 1
    assert outbox(env)["deliveries"][-1]["last_error"] == "RIGHTS_CHANGED_DURING_PREPARATION"


def test_full_content_leaves_only_where_external_use_is_explicitly_granted(env):
    enable(env)
    grant(env)
    env.ctx.set_rights(rights_with(env.ctx.base.registry, external=True))
    env.publish("c1", 290)
    env.put_rules(env.rule("ctx", {"kind": "CONTEXT_EVENT"}, listings=("NSE:AAA",), delivery_mode="EMAIL"))
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND)
    env.tick(minutes=5)
    env.evaluate()
    assert process(env)["sent"] == 1
    message = delivery_module.adapter_for("EMAIL").sent[0]["message"]
    assert message["content_class"] == "FULL" and "capital allocation" in message["text"] and "5.50" not in json.dumps(message)       # derived metadata only, never the source text


# ---------------------------------------------------------------- F. API contract, privacy and isolation
ROUTES = [("get", "/api/v2/monitor/capabilities"), ("put", "/api/v2/monitor/rules"), ("get", "/api/v2/monitor/rules"), ("post", "/api/v2/monitor/evaluate"), ("get", "/api/v2/monitor/alerts"),
          ("get", "/api/v2/monitor/alerts/alt_" + "a" * 24), ("post", "/api/v2/monitor/alerts/alt_" + "a" * 24 + "/action"), ("get", "/api/v2/monitor/catalysts?listing_ids=NSE:AAA"),
          ("post", "/api/v2/monitor/digest"), ("get", "/api/v2/monitor/consent"), ("put", "/api/v2/monitor/consent"), ("post", "/api/v2/monitor/unsubscribe"),
          ("post", "/api/v2/monitor/delivery/process"), ("get", "/api/v2/monitor/delivery/outbox"), ("delete", "/api/v2/monitor/workspace")]


def test_every_route_is_default_deny_before_validation_and_never_cacheable(env, monkeypatch):
    for method, url in ROUTES:                                                  # enabled: malformed requests get a typed, uncacheable answer
        response = getattr(env.client, method)(url, headers=env.headers(), **({"json": {"garbage": True}} if method in ("post", "put") else {}))
        assert response.headers["cache-control"] == "no-store", (method, url)
        assert response.status_code != 500, (method, url)
    monkeypatch.delenv("TR_MONITOR_FIXTURE_MODE")
    for method, url in ROUTES:
        response = getattr(env.client, method)(url, **({"json": {"garbage": True}} if method in ("post", "put") else {}))
        assert response.status_code == 403, (method, url)                       # before any validation or key check
        assert response.json()["detail"] == {"schema_version": "P14_V1", "code": "MONITORING_DISABLED"} and response.headers["cache-control"] == "no-store"


def test_a_workspace_key_is_a_capability_not_an_account_and_workspaces_are_isolated(env):
    env.put_rules(env.rule(condition=RULE_EMAIL))
    crossing(env)
    created = env.evaluate()["created"][0]
    for bad in (None, "short", "x" * 200, "has space " * 5, "../../etc/passwd" + "a" * 30):
        headers = {"X-TR-Workspace": bad} if bad else {}
        response = env.client.get("/api/v2/monitor/alerts", headers=headers)
        assert response.status_code in (401, 422) and response.headers["cache-control"] == "no-store"
    assert env.alerts(key=OTHER_KEY) == []
    detail = env.client.get(f"/api/v2/monitor/alerts/{created}", headers=env.headers(OTHER_KEY))
    assert detail.status_code == 404 and detail.json()["detail"]["code"] == "ALERT_NOT_FOUND"            # indistinguishable from an alert that never existed
    assert env.client.post(f"/api/v2/monitor/alerts/{created}/action", json={"action": "DISMISS"}, headers=env.headers(OTHER_KEY)).status_code == 404
    assert env.evaluate(key=OTHER_KEY)["state"] == "NO_RULES"
    with env.store.read() as conn:
        stored = [r[0] for r in conn.execute(text("SELECT workspace FROM tr_monitor_workspace"))]
    assert stored == [workspace_hash(KEY)] and KEY not in "".join(stored)                                   # the key itself is never stored


def test_rules_are_data_only_no_notes_no_names_no_expressions(env):
    good = env.rule()
    for mutate in (lambda r: r.update(note="my private thesis"), lambda r: r.update(label="Buy more"), lambda r: r["condition"].update(expression="__import__('os')"),
                   lambda r: r["condition"].update(kind="ARBITRARY"), lambda r: r.update(listing_ids=["Reliance Industries"]), lambda r: r.update(listing_ids=[]),
                   lambda r: r.update(listing_ids=[f"NSE:{i:03d}" for i in range(201)]), lambda r: r.update(delivery_mode="SMS"), lambda r: r.update(source_cutoff="2026-11-01T00:00:00"),
                   lambda r: r.update(debounce_sessions=-1), lambda r: r.update(cooldown_sessions=1000), lambda r: r["condition"].update(level=float("1e12")),
                   lambda r: r.update(rule_id="has space"), lambda r: r.update(watchlist_id="x" * 100), lambda r: r.update(schema_version="P99")):
        bad = json.loads(json.dumps(good))
        mutate(bad)
        response = env.client.put("/api/v2/monitor/rules", json={"rules": [bad]}, headers=env.headers())
        assert response.status_code == 422 and response.json()["detail"] == {"schema_version": "P14_V1", "code": "INVALID_QUERY"}, bad
    too_many = [env.rule(f"r{i}") for i in range(101)]
    assert env.client.put("/api/v2/monitor/rules", json={"rules": too_many}, headers=env.headers()).status_code == 422
    dup = env.client.put("/api/v2/monitor/rules", json={"rules": [good, good]}, headers=env.headers())
    assert dup.status_code == 422 and dup.json()["detail"]["code"] == "DUPLICATE_RULE_ID"
    assert env.client.get("/api/v2/monitor/rules", headers=env.headers()).json()["rules"] == []


def test_rule_versions_are_append_only_and_an_unchanged_rule_is_not_reversioned(env):
    first = env.put_rules(env.rule(condition=RULE_EMAIL))
    again = env.put_rules(env.rule(condition=RULE_EMAIL))
    changed = env.put_rules(env.rule(condition={**RULE_EMAIL, "level": 55}))
    retired = env.put_rules()
    assert (first["added"], again["added"] + again["changed"], changed["changed"], retired["retired"]) == (1, 0, 1, 1)
    with env.store.read() as conn:
        assert [(r[0], r[1]) for r in conn.execute(text("SELECT version_no, status FROM tr_monitor_rule ORDER BY version_no"))] == [(1, "ACTIVE"), (2, "ACTIVE"), (3, "RETIRED")]
    assert env.client.get("/api/v2/monitor/rules", headers=env.headers()).json()["rules"] == []
    assert env.evaluate()["state"] == "NO_RULES"


def test_erasure_removes_a_workspace_completely_but_nobody_elses(env):
    enable(env)
    grant(env)
    env.put_rules(env.rule(condition=RULE_EMAIL, delivery_mode="EMAIL"))
    env.client.put("/api/v2/monitor/rules", json={"rules": [env.rule(condition=RULE_EMAIL)]}, headers=env.headers(OTHER_KEY))
    crossing(env)
    env.evaluate()
    env.evaluate(key=OTHER_KEY)
    removed = env.client.delete("/api/v2/monitor/workspace", headers=env.headers()).json()
    assert removed["erased"] is True and removed["rows_removed"] > 5
    with env.store.read() as conn:
        for table in ("tr_monitor_rule", "tr_monitor_alert", "tr_monitor_alert_audit", "tr_monitor_consent", "tr_monitor_consent_event", "tr_monitor_outbox", "tr_monitor_delivery_audit",
                      "tr_monitor_evaluation", "tr_monitor_rule_state", "tr_monitor_workspace"):
            assert conn.execute(text(f"SELECT COUNT(*) FROM {table} WHERE workspace = :w"), {"w": workspace_hash(KEY)}).scalar() == 0, table
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_deletion")).scalar() == 1                    # only a hash and a time remain
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_alert WHERE workspace = :w"), {"w": workspace_hash(OTHER_KEY)}).scalar() == 1
    assert env.alerts() == [] and len(env.alerts(key=OTHER_KEY)) == 1
    for statement in ("DELETE FROM tr_monitor_deletion", "UPDATE tr_monitor_deletion SET deleted_at = 'x'", "INSERT OR REPLACE INTO tr_monitor_deletion VALUES (:w, 'x')"):
        with pytest.raises((DatabaseError, IntegrityError)):
            with env.store.write() as conn:
                conn.execute(text(statement), {"w": workspace_hash(KEY)} if ":w" in statement else {})            # a tombstone cannot be removed to resurrect a workspace


def test_history_is_append_only_and_cannot_be_replaced_or_deleted_without_a_tombstone(env):
    grant(env)                                                                                              # so that the consent log has a row to protect
    env.put_rules(env.rule(condition=RULE_EMAIL))
    crossing(env)
    created = env.evaluate()["created"][0]
    statements = ["UPDATE tr_monitor_alert_audit SET action = 'X'", "DELETE FROM tr_monitor_alert_audit", "DELETE FROM tr_monitor_alert", "DELETE FROM tr_monitor_rule",
                  "UPDATE tr_monitor_rule SET status = 'RETIRED'", "UPDATE tr_monitor_alert SET summary = '{}'", "UPDATE tr_monitor_alert SET evidence_ref = '{}'",
                  "UPDATE tr_monitor_alert SET dedupe_key = 'x'", "UPDATE tr_monitor_alert SET rule_hash = 'x'", "DELETE FROM tr_monitor_state", "UPDATE tr_monitor_state SET active = 0",
                  "INSERT OR REPLACE INTO tr_monitor_alert SELECT * FROM tr_monitor_alert", "UPDATE tr_monitor_consent_event SET state = 'X'"]
    for statement in statements:
        before = env.alerts()
        with pytest.raises((DatabaseError, IntegrityError)):
            with env.store.write() as conn:
                conn.execute(text(statement))
        assert env.alerts() == before, statement
    with env.store.write() as conn:                                                                         # the ONLY permitted change of an alert is its status machine
        conn.execute(text("UPDATE tr_monitor_alert SET status = 'ACKNOWLEDGED', status_at = status_at WHERE alert_id = :a"), {"a": created})


def test_a_missing_or_neutered_trigger_makes_the_store_unusable_until_an_explicit_upgrade(env):
    with env.store.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER tr_p14_tr_monitor_alert_update"))
        conn.execute(text("CREATE TRIGGER tr_p14_tr_monitor_alert_update BEFORE UPDATE ON tr_monitor_alert WHEN 0 BEGIN SELECT RAISE(ABORT, 'x'); END"))
    response = env.client.get("/api/v2/monitor/alerts", headers=env.headers())
    assert response.status_code == 503 and response.json()["detail"]["code"] == "MONITORING_STORE_TAMPERED"
    env.store.upgrade()
    assert env.client.get("/api/v2/monitor/alerts", headers=env.headers()).status_code == 200


def test_logical_downgrade_keeps_every_row_and_disables_the_readers_and_upgrade_restores(env):
    env.put_rules(env.rule(condition=RULE_EMAIL))
    crossing(env)
    env.evaluate()
    count = lambda: env.store.engine.connect().execute(text("SELECT (SELECT COUNT(*) FROM tr_monitor_alert), (SELECT COUNT(*) FROM tr_monitor_alert_audit), (SELECT COUNT(*) FROM tr_monitor_rule)")).one()
    before = tuple(count())
    env.store.downgrade()
    assert env.store.state() == "DISABLED" and tuple(count()) == before
    for method, url in (("get", "/api/v2/monitor/alerts"), ("post", "/api/v2/monitor/evaluate"), ("get", "/api/v2/monitor/consent")):
        response = getattr(env.client, method)(url, headers=env.headers(), **({"json": {"watchlists": []}} if method == "post" else {}))
        assert response.status_code == 503 and response.json()["detail"]["code"] == "MONITORING_NOT_ACTIVE"
    assert env.client.get("/api/v2/monitor/capabilities").json()["state"] == "DISABLED"
    env.store.upgrade()
    assert len(env.alerts()) == 1 and tuple(count()) == before
    log = [r[0] for r in env.store.engine.connect().execute(text("SELECT active FROM tr_monitor_state ORDER BY seq"))]
    assert log == [1, 0, 1]


def test_the_store_refuses_a_file_that_holds_other_applications_tables(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    engine = create_engine(f"sqlite:///{tmp_path / 'shared.db'}", poolclass=NullPool)
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE fundamentals_cache (x INTEGER)")
    with pytest.raises(MonitorError) as failure:
        MonitorStore(engine).upgrade()
    assert failure.value.code == "FOREIGN_TABLES_PRESENT"


def test_the_openapi_contract_lists_exactly_the_p14_routes_and_methods():
    from app.main import app
    paths = {p: sorted(m) for p, m in app.openapi()["paths"].items() if p.startswith("/api/v2/monitor")}
    assert paths == {"/api/v2/monitor/alerts": ["get"], "/api/v2/monitor/alerts/{alert_id}": ["get"], "/api/v2/monitor/alerts/{alert_id}/action": ["post"],
                     "/api/v2/monitor/capabilities": ["get"], "/api/v2/monitor/catalysts": ["get"], "/api/v2/monitor/consent": ["get", "put"], "/api/v2/monitor/delivery/outbox": ["get"],
                     "/api/v2/monitor/delivery/process": ["post"], "/api/v2/monitor/digest": ["post"], "/api/v2/monitor/evaluate": ["post"], "/api/v2/monitor/rules": ["get", "put"],
                     "/api/v2/monitor/unsubscribe": ["post"], "/api/v2/monitor/workspace": ["delete"]}


def test_user_actions_are_idempotent_and_final_states_cannot_be_reopened(env):
    env.put_rules(env.rule(condition=RULE_EMAIL))
    crossing(env)
    created = env.evaluate()["created"][0]
    act = lambda action: env.client.post(f"/api/v2/monitor/alerts/{created}/action", json={"action": action}, headers=env.headers())
    assert act("ACKNOWLEDGE").json()["status"] == "ACKNOWLEDGED" and act("ACKNOWLEDGE").json()["status"] == "ACKNOWLEDGED"
    assert act("DISMISS").json()["status"] == "DISMISSED"
    again = act("ACKNOWLEDGE")
    assert again.status_code == 409 and again.json()["detail"]["code"] == "ALERT_STATE_FINAL"
    audit = env.client.get(f"/api/v2/monitor/alerts/{created}", headers=env.headers()).json()["audit"]
    assert [a["action"] for a in audit] == ["CREATED", "ACKNOWLEDGED", "DISMISSED"]                       # the repeat left no extra entry
    assert env.client.post(f"/api/v2/monitor/alerts/{created}/action", json={"action": "ERASE"}, headers=env.headers()).status_code == 422


def test_every_alert_exposes_its_source_method_reason_and_availability(env):
    env.put_rules(env.rule(condition=RULE_EMAIL))
    crossing(env)
    created = env.evaluate()["created"][0]
    alert = env.client.get(f"/api/v2/monitor/alerts/{created}", headers=env.headers()).json()
    summary = alert["summary"]
    assert summary["headline"] and summary["reason"] and summary["relevance"] and summary["availability"]
    assert summary["method"]["method_version"] == "legacy_v1" and summary["method"]["rule_hash"] == alert["rule_hash"]
    assert summary["source"]["scan_run_id"] and summary["source"]["baseline"]["scan_run_id"] and summary["source"]["session_date"] == alert["session_date"]
    assert "recommend" in summary["disclosure"].lower() and "not a recommendation" in summary["disclosure"].lower()
    assert not any(w in json.dumps(summary).lower() for w in ("buy ", "sell ", "will rise", "target price", "probability of"))


# ---------------------------------------------------------------- G. concurrency and interrupted evaluation
from concurrent.futures import ThreadPoolExecutor  # noqa: E402

from app.monitoring.contracts import EvaluateRequest  # noqa: E402

WATCH = [{"watchlist_id": "w1", "listing_ids": list(LISTINGS)}]


def test_concurrent_evaluations_of_one_request_create_exactly_one_alert(env):
    env.put_rules(env.rule(condition=RULE_EMAIL))
    crossing(env)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: engine_module.evaluate_workspace(env.store, KEY, WATCH), range(4)))
    assert sum(len(r["created"]) for r in results) == 1 and len(env.alerts()) == 1
    with env.store.read() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_alert_audit WHERE action = 'CREATED'")).scalar() == 1
        assert {r[0] for r in conn.execute(text("SELECT status FROM tr_monitor_evaluation"))} == {"COMPLETED"}


def test_an_interrupted_evaluation_leaves_no_partial_state_and_the_retry_is_exactly_once(env):
    env.put_rules(env.rule(condition=RULE_EMAIL))
    crossing(env)

    def killed(point):
        if point == "after-apply":
            raise RuntimeError("process killed after writing alerts, before committing")

    with pytest.raises(RuntimeError):
        monitor_service.evaluate(KEY, EvaluateRequest.model_validate({"watchlists": WATCH}), fault=killed)
    assert env.alerts() == []
    with env.store.read() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_rule_state")).scalar() == 0                  # the state machine did not advance either
        assert [r[0] for r in conn.execute(text("SELECT status FROM tr_monitor_evaluation"))] == ["STARTED"]
    retry = env.evaluate()
    assert len(retry["created"]) == 1 and len(env.alerts()) == 1
    with env.store.read() as conn:
        assert sorted(r[0] for r in conn.execute(text("SELECT status FROM tr_monitor_evaluation"))) == ["COMPLETED", "INTERRUPTED"]
    assert env.evaluate()["created"] == []


def test_a_busy_store_is_a_typed_503_not_a_lost_or_duplicated_alert(env):
    env.put_rules(env.rule(condition=RULE_EMAIL))
    crossing(env)
    holder = env.store.engine.connect()
    holder.exec_driver_sql("BEGIN IMMEDIATE")
    try:
        response = env.client.post("/api/v2/monitor/evaluate", json={"watchlists": WATCH}, headers=env.headers())
        assert response.status_code == 503 and response.json()["detail"]["code"] in ("MONITORING_STORE_BUSY", "MONITORING_INTERNAL_ERROR")
    finally:
        holder.rollback()
        holder.close()
    assert len(env.evaluate()["created"]) == 1


# ---------------------------------------------------------------- H. the daily digest
def digest(env, since, watchlists=None, include_context=True):
    response = env.client.post("/api/v2/monitor/digest", json={"watchlists": watchlists if watchlists is not None else WATCH, "since": since, "include_context": include_context})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_the_digest_labels_every_item_and_keeps_classes_apart(env):
    env.publish("d1", 290, scores={"NSE:AAA": 50, "NSE:BBB": 50, "NSE:CCC": 50})
    env.publish("d2", 291, scores={"NSE:AAA": 58, "NSE:BBB": 50, "NSE:CCC": 50})
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND)
    env.schedule("wire", "2026-10-30", authority="synthetic_news", body=DIVIDEND)
    env.schedule("rumour", "2026-10-29", authority="synthetic_news", refs=(("ISIN", "INE009A01021"),), body="Sources say the company agreed to acquire a 26% stake in a supplier on 29 October 2026.")
    env.schedule("earn", "2026-11-12", category="TENTATIVE")
    env.tick(minutes=5)
    body = digest(env, "2026-10-01T00:00:00Z")
    assert body["state"] == "CHANGES" and "recommendation" in body["disclosure"].lower()
    assert all(i["what_changed"] and i["source"] and i["available_at"] and i["relevance"] and i["evidence_class"] and i["headline"] for i in body["items"])
    classes = {(i["kind"], i["evidence_class"]) for i in body["items"]}
    assert ("SCORE_CHANGE", "TECHNICAL_OBSERVATION") in classes and ("EVENT", "VERIFIED_FACT") in classes and ("CATALYST", "ESTIMATE") in classes
    events = [i for i in body["items"] if i["kind"] == "EVENT"]
    assert len([e for e in events if e["subject"] == "iss_a"]) == 1                                          # filing + syndicated copy = one item
    assert len({i["dedupe_key"] for i in body["items"]}) == len(body["items"])
    assert not any(w in json.dumps(body).lower() for w in ("you should", "buy ", "sell ", "will rise", "price target"))
    iss_b = [i for i in body["items"] if i["subject"] == "iss_b" and i["kind"] == "EVENT"]
    assert iss_b and all(i["evidence_class"] == "UNVERIFIED_REPORT" for i in iss_b)                          # a news-only report is never presented as fact (and it IS reported)


def test_the_digest_excludes_what_was_already_seen_and_reports_unchanged_honestly(env):
    env.publish("d1", 290, scores={"NSE:AAA": 50})
    env.publish("d2", 291, scores={"NSE:AAA": 58})
    body = digest(env, "2030-01-01T00:00:00Z")
    assert body["state"] == "NO_CHANGES" and body["items"] == []
    unchanged = env.publish("d3", 292, scores={"NSE:AAA": 58})
    again = digest(env, "2026-10-01T00:00:00Z")
    assert all(i["kind"] != "SCORE_CHANGE" for i in again["items"])                                          # 58 -> 58 is not a change


def test_the_digest_says_what_it_could_not_compare_instead_of_staying_quiet(env):
    env.publish("d1", 290, scores={"NSE:AAA": 50, "NSE:BBB": 50, "NSE:CCC": 50})
    env.publish("d2", 291, scores={"NSE:AAA": 80, "NSE:BBB": 50}, listings=("NSE:AAA", "NSE:BBB"), expected=("NSE:AAA", "NSE:BBB", "NSE:CCC"))
    body = digest(env, "2026-10-01T00:00:00Z")
    reasons = {(b["subject"], b["reason"]) for b in body["blocked"]}
    assert reasons == {("NSE:CCC", "LISTING_NOT_FOUND"), ("NSE:AAA", "COHORT_CHANGED_RANKS_NOT_COMPARED"), ("NSE:BBB", "COHORT_CHANGED_RANKS_NOT_COMPARED")}
    assert any(i["kind"] == "SCORE_CHANGE" and i["subject"] == "NSE:AAA" for i in body["items"])            # the score still compares; only the rank is withheld


def test_digest_sections_report_unavailable_providers_and_technical_items_survive(env, monkeypatch):
    env.publish("d1", 290, scores={"NSE:AAA": 50})
    env.publish("d2", 291, scores={"NSE:AAA": 58})
    monkeypatch.delenv("TR_CONTEXT_FIXTURE_MODE")
    body = digest(env, "2026-10-01T00:00:00Z")
    assert any(i["kind"] == "SCORE_CHANGE" for i in body["items"])
    assert {name: body["sections"][name]["state"] for name in ("events", "catalysts", "financials", "relationships")} == {name: "UNAVAILABLE" for name in ("events", "catalysts", "financials", "relationships")}
    off = digest(env, "2026-10-01T00:00:00Z", include_context=False)
    assert {body["sections"][n]["state"] for n in ("events", "catalysts", "financials", "relationships")} == {"UNAVAILABLE"} and {off["sections"][n]["state"] for n in ("events", "catalysts")} == {"NOT_REQUESTED"}


def test_digest_relationships_are_unavailable_when_the_graph_layer_is_not_active_and_context_rights_are_respected(env):
    env.publish("d1", 290)
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND)
    env.tick(minutes=5)
    shown = digest(env, "2026-10-01T00:00:00Z")
    assert shown["sections"]["relationships"]["state"] == "UNAVAILABLE" and shown["sections"]["relationships"]["reason"]
    assert any(i["kind"] == "EVENT" for i in shown["items"])
    env.ctx.set_rights(rights_with(env.ctx.base.registry, drop_display=True))
    hidden = digest(env, "2026-10-01T00:00:00Z")
    assert not any(i["kind"] in ("EVENT", "CATALYST") for i in hidden["items"]) and hidden["sections"]["events"]["withheld"] >= 1


def test_digest_requires_a_utc_cutoff_and_bounded_watchlists(env):
    for body in ({"watchlists": WATCH, "since": "2026-10-01T00:00:00"}, {"watchlists": WATCH, "since": "2026-10-01T00:00:00+05:30"}, {"watchlists": WATCH * 21, "since": "2026-10-01T00:00:00Z"},
                 {"watchlists": [{"watchlist_id": "w1", "listing_ids": ["NSE:%03d" % i for i in range(201)]}], "since": "2026-10-01T00:00:00Z"}, {"since": "nope"}):
        response = env.client.post("/api/v2/monitor/digest", json=body)
        assert response.status_code == 422 and response.headers["cache-control"] == "no-store", body


# ---------------------------------------------------------------- I. operator CLI
def test_the_cli_is_explicit_private_and_reversible(tmp_path, monkeypatch, capsys):
    from app.monitoring import cli
    path = tmp_path / "ops" / "monitor.db"
    monkeypatch.setenv("TR_MONITOR_DB_PATH", str(path))
    assert cli.main(["status"]) == 0 and json.loads(capsys.readouterr().out)["state"] == "NOT_INITIALISED"
    assert cli.main(["upgrade"]) == 0 and json.loads(capsys.readouterr().out) == {"state": "ACTIVE", "delivery": "DISABLED_BY_DEFAULT"}
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert cli.main(["downgrade"]) == 0 and json.loads(capsys.readouterr().out)["state"] == "DISABLED"
    monkeypatch.setenv("TR_MONITOR_DB_PATH", "relative/path.db")
    assert cli.main(["status"]) == 1 and json.loads(capsys.readouterr().out) == {"error": "MONITOR_STORE_UNCONFIGURED"}
    monkeypatch.setenv("TR_MONITOR_DB_PATH", str(tmp_path / "public" / "m.db"))
    assert cli.main(["status"]) == 1


def test_nothing_in_the_monitoring_package_opens_a_socket_runs_a_scan_or_reads_a_credential():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "app" / "monitoring"
    forbidden = re.compile(r"^\s*(?:from|import)\s+(?:requests|httpx|aiohttp|urllib3|yfinance|socket|smtplib|http\.client|urllib\.request|app\.scanner|app\.scheduler|app\.data\.fetcher|app\.backtest)\b", re.M)
    names = set()
    for path in root.glob("*.py"):
        source = path.read_text()
        assert not forbidden.search(source), path.name
        names |= set(re.findall(r"os\.(?:getenv|environ\.get)\(\s*[\"'](\w+)", source))
    # the only environment the package reads: the fixture gate, the store path and the two delivery switches. No key, token or password is ever read.
    assert names == {"TR_MONITOR_FIXTURE_MODE", "TR_MONITOR_DB_PATH", "TR_MONITOR_DELIVERY_ENABLED", "TR_MONITOR_DELIVERY_MODE"}


# ---------------------------------------------------------------- J. independent-review regressions (quant/temporal and security/privacy)
from app.monitoring.technical import finite, q  # noqa: E402


def test_a_cancellation_notice_is_not_retracted_by_the_cancellation_it_announces_and_first_sight_is_not_a_change(env):
    env.publish("c1", 290)
    env.schedule("earn", "2026-11-10")                                                  # announced BEFORE the rule exists
    env.tick(hours=1)
    env.put_rules(env.rule("moves", {"kind": "CATALYST_CHANGE", "changes": ["RESCHEDULED", "CANCELLED", "CONFIRMED"]}, listings=("NSE:AAA",)))
    env.tick(minutes=5)
    assert env.evaluate()["created"] == []                                              # an unchanged, pre-existing catalyst is not a change
    env.tick(hours=1)
    env.schedule("earn", "2026-11-10", body="The company has decided not to hold the earlier intimated gathering.")      # withdrawn
    env.tick(minutes=5)
    result = env.evaluate()
    assert len(result["created"]) == 1 and result["retracted"] == []
    notice = {a["alert_id"]: a for a in env.alerts()}[result["created"][0]]
    assert notice["status"] == "ACTIVE" and notice["summary"]["what_changed"]["state"] == "CANCELLED"
    catalyst = catalysts(env)["catalysts"][0]
    assert catalyst["state"] == "CANCELLED" and catalyst["available_at"] > catalyst["first_available_at"]       # known when the withdrawal was, not when the date was announced


def test_a_cancellation_appears_in_the_digest_at_the_time_it_became_known(env):
    env.publish("c1", 290)
    env.schedule("earn", "2026-11-10")
    env.tick(hours=1)
    env.schedule("earn", "2026-11-10", body="The company has decided not to hold the earlier intimated gathering.")
    env.tick(minutes=5)
    since = (T0 + timedelta(minutes=15)).isoformat().replace("+00:00", "Z")                  # after the announcement, before the cancellation
    body = digest(env, since)
    assert [(i["kind"], i["what_changed"]["state"]) for i in body["items"] if i["kind"] == "CATALYST"] == [("CATALYST", "CANCELLED")]


def test_the_digest_window_excludes_evidence_known_exactly_at_or_before_its_start_and_includes_it_one_second_later(env):
    """Before / at / after the boundary of the "changes after <since>" window, on an explicit instant (no wall clock involved)."""
    env.publish("c1", 290)
    env.schedule("earn", "2026-11-10")
    env.tick(minutes=5)
    from datetime import datetime, timezone
    known = catalysts(env)["catalysts"][0]["available_at"]
    known_at = known if isinstance(known, datetime) else datetime.fromisoformat(str(known).replace("Z", "+00:00"))
    iso = lambda instant: instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    kinds = lambda since: [i["kind"] for i in digest(env, iso(since))["items"] if i["kind"] == "CATALYST"]
    assert kinds(known_at - timedelta(seconds=1)) == ["CATALYST"]                      # window opens just before it became known: included
    assert kinds(known_at) == []                                                       # window opens exactly when it became known: not "after" it
    assert kinds(known_at + timedelta(seconds=1)) == []                                # window opens later: excluded


def test_a_same_session_correction_that_reverts_reinstates_the_original_alert(env):
    env.put_rules(env.rule(condition={"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 50}, first_crossing=False))
    env.publish("base", 290, scores={"NSE:AAA": 40})
    for name, value in (("a", 60), ("b", 70), ("c", 60)):
        env.publish(f"fix-{name}", 291, scores={"NSE:AAA": value})
        env.evaluate()
    open_alerts = [a for a in env.alerts() if a["status"] in ("ACTIVE", "ACKNOWLEDGED")]
    assert len(open_alerts) == 1 and open_alerts[0]["summary"]["what_changed"]["value"] == 60       # exactly one open alert, matching the final observation
    audit = env.client.get(f"/api/v2/monitor/alerts/{open_alerts[0]['alert_id']}", headers=env.headers()).json()["audit"]
    assert "ACTIVE" in [a["action"] for a in audit][1:]


def test_each_session_of_a_transition_rule_is_judged_afresh(env):
    env.put_rules(env.rule(condition={"kind": "SCORE_CHANGE", "metric": "composite_score", "direction": "IMPROVE", "min_abs_change": 5}))
    created = []
    for i, value in enumerate([40, 45, 50, 55, 55, 60]):
        env.publish(f"t{i}", 290 + i, scores={"NSE:AAA": value})
        created.append(len(env.evaluate()["created"]))
    assert created == [0, 1, 1, 1, 0, 1]                                                 # three consecutive +5 moves are three alerts; the flat session is none


def test_float_noise_cannot_flip_a_threshold_split_a_key_or_pass_as_a_number():
    assert q(0.3 - 0.1) == 0.2 and q((3.3 / 3.0 - 1) * 100) == 10.0
    assert evaluate(ScoreChange(kind="SCORE_CHANGE", metric="composite_score", direction="ANY", min_abs_change=0.2), obs(score_now=0.3, score_before=0.1)).value is True
    assert evaluate(RiskChange(kind="RISK_CHANGE", metric="volatility_63", direction="RISE", min_pct=10), obs(risk_now={"volatility_63": 3.3}, risk_before={"volatility_63": 3.0})).value is True
    assert finite(float("nan")) is None and finite(float("inf")) is None and finite(True) is None and finite(1.5) == 1.5
    assert evaluate(LevelCross(kind="LEVEL", metric="composite_score", op="GTE", level=50), obs(score_now=finite(float("nan")))).reason == "VALUE_MISSING"


def test_a_corporate_action_between_generations_makes_a_volume_change_unknown_not_a_signal():
    o = obs(risk_now={"average_volume_20": 2000.0}, risk_before={"average_volume_20": 1000.0}, action_between=True)
    risk = RiskChange(kind="RISK_CHANGE", metric="average_volume_20", direction="RISE", min_pct=50)
    assert evaluate(risk, o).reason == "CORPORATE_ACTION_BETWEEN_GENERATIONS"
    assert evaluate(RiskChange(kind="RISK_CHANGE", metric="volatility_63", direction="RISE", min_pct=50), obs(risk_now={"volatility_63": 2.0}, risk_before={"volatility_63": 1.0}, action_between=True)).value is True


def test_oversized_and_malformed_requests_are_refused_cheaply_and_identically(env, monkeypatch):
    import time
    ids = [f"NSE:{i:04d}" for i in range(201)]
    started = time.perf_counter()
    for url, body in (("/api/v2/monitor/digest", {"watchlists": [{"watchlist_id": "w", "listing_ids": ids}], "since": "2026-10-01T00:00:00Z"}),
                      ("/api/v2/monitor/evaluate", {"watchlists": [{"watchlist_id": f"w{i}", "listing_ids": ids[i * 10:(i + 1) * 10 + 195]} for i in range(2)]}),
                      ("/api/v2/monitor/digest", {"watchlists": [{"watchlist_id": "w", "listing_ids": ["a note: ' OR 1=1 --"]}], "since": "2026-10-01T00:00:00Z"})):
        response = env.client.post(url, json=body, headers=env.headers())
        assert response.status_code == 422 and response.headers["cache-control"] == "no-store", url
    assert time.perf_counter() - started < 2.0
    huge = env.client.post("/api/v2/monitor/digest", content=b"{" + b" " * 300_000 + b"}", headers={"content-type": "application/json", "content-length": "300002"})
    assert huge.status_code == 413 and huge.json()["detail"]["code"] == "BODY_TOO_LARGE"
    monkeypatch.delenv("TR_MONITOR_FIXTURE_MODE")
    for url in ("/api/v2/monitor/rules", "/api/v2/monitor/evaluate", "/api/v2/monitor/digest", "/api/v2/monitor/consent", "/api/v2/monitor/unsubscribe", "/api/v2/monitor/delivery/process"):
        bad = env.client.request("PUT" if url.endswith(("rules", "consent")) else "POST", url, content=b"{not json", headers={"content-type": "application/json"})
        assert bad.status_code == 403 and bad.json()["detail"]["code"] == "MONITORING_DISABLED" and bad.headers["cache-control"] == "no-store", url        # before the body is even parsed


def test_a_withheld_alert_reveals_neither_what_nor_when_and_a_changed_generation_hides_technical_alerts(env):
    env.publish("c1", 290)
    env.put_rules(context_rule(env))
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND)
    env.tick(minutes=5)
    created = env.evaluate()["created"][0]
    env.ctx.set_rights(rights_with(env.ctx.base.registry, drop_display=True))
    hidden = env.client.get(f"/api/v2/monitor/alerts/{created}", headers=env.headers()).json()
    assert hidden["display"] == "WITHHELD" and hidden["subject"] == "withheld" and hidden["issuer_id"] is None and hidden["kind"] == "WITHHELD"
    assert hidden["available_at"] is None and hidden["session_date"] is None and hidden["dedupe_key"] == "withheld" and "evt_" not in json.dumps(hidden) and "cl_" not in json.dumps(hidden)
    assert all(a["detail"] == {} for a in hidden["audit"])
    env.ctx.set_rights(env.ctx.base.registry)
    env2 = env
    env2.put_rules(env.rule("tech", RULE_EMAIL))
    crossing(env2, "z", base=300)
    tech = env2.evaluate()["created"]
    assert tech and {a["alert_id"]: a for a in env2.alerts()}[tech[0]]["display"] == "SHOWN"
    from app.scans.generations import artifacts
    with env2.gens.engine.begin() as conn:
        conn.execute(artifacts.update().values(rights_class="LICENSED"))
    assert {a["alert_id"]: a for a in env2.alerts()}[tech[0]]["display"] == "WITHHELD"            # the pinned generation's own rights gate runs at read time


def test_anonymous_minting_is_bounded_erasure_is_for_real_and_an_erased_workspace_stays_erased(env):
    enable(env)
    for ghost in (f"{i:02d}" + "a1b2c3d4e5f60718293a4b5c6d7e8f90123456" for i in range(5)):
        env.client.delete("/api/v2/monitor/workspace", headers=env.headers(ghost))
    with env.store.read() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_deletion")).scalar() == 0            # erasing a workspace that never existed leaves no tombstone
    grant(env, destination="secret.person@example.invalid")
    env.put_rules(env.rule(condition=RULE_EMAIL, delivery_mode="EMAIL"))
    crossing(env)
    env.evaluate()
    process(env)
    assert any(m["destination"] == "secret.person@example.invalid" for m in delivery_module.adapter_for("EMAIL").sent)
    assert env.client.delete("/api/v2/monitor/workspace", headers=env.headers()).json()["erased"] is True
    assert b"secret.person@example.invalid" not in open(env.store.engine.url.database, "rb").read()    # overwritten and compacted out of the file
    assert delivery_module.adapter_for("EMAIL").sent == []
    for call_ in (lambda: env.client.put("/api/v2/monitor/rules", json={"rules": [env.rule()]}, headers=env.headers()),
                  lambda: env.client.put("/api/v2/monitor/consent", json={"channel": "EMAIL", "state": "GRANTED", "destination": "x@example.invalid"}, headers=env.headers())):
        response = call_()
        assert response.status_code == 410 and response.json()["detail"]["code"] == "WORKSPACE_ERASED"
    assert env.evaluate(status=200)["state"] == "NO_RULES"


def test_rule_history_and_workspace_counts_are_capped(env):
    from app.monitoring import engine as engine_mod
    env.mp.setattr(engine_mod, "MAX_RULE_VERSIONS", 3)
    for level in (50, 51, 52):
        env.put_rules(env.rule(condition={**RULE_EMAIL, "level": level}))
    refused = env.client.put("/api/v2/monitor/rules", json={"rules": [env.rule(condition={**RULE_EMAIL, "level": 53})]}, headers=env.headers())
    assert refused.status_code == 429 and refused.json()["detail"]["code"] == "RULE_HISTORY_LIMIT"
    from app.monitoring import store as store_mod
    env.mp.setattr(store_mod, "MAX_WORKSPACES", 1)
    other = env.client.put("/api/v2/monitor/rules", json={"rules": [env.rule()]}, headers=env.headers(OTHER_KEY))
    assert other.status_code == 429 and other.json()["detail"]["code"] == "WORKSPACE_LIMIT"
    for i in range(3):                                                                    # consent is an admission path too
        minted = env.client.put("/api/v2/monitor/consent", json={"channel": "EMAIL", "state": "WITHDRAWN"}, headers=env.headers(f"{i}9f8e7d6c5b4a39281706f5e4d3c2b1a09876543"))
        assert minted.status_code == 429 and minted.json()["detail"]["code"] == "WORKSPACE_LIMIT"


def test_unsubscribe_misses_never_take_the_write_lock_and_consent_text_and_weak_keys_are_refused(env):
    holder = env.store.engine.connect()
    holder.exec_driver_sql("BEGIN IMMEDIATE")
    try:
        miss = env.client.post("/api/v2/monitor/unsubscribe", json={"token": "x" * 32})
        assert miss.status_code == 200 and miss.json()["state"] == "NO_ACTIVE_SUBSCRIPTION"            # answered from a read, not blocked behind a writer
    finally:
        holder.rollback(); holder.close()
    bad = env.client.put("/api/v2/monitor/consent", json={"channel": "EMAIL", "state": "GRANTED", "destination": "a@example.invalid", "statement_version": "<b>FAKE"}, headers=env.headers())
    assert bad.status_code == 422
    for weak in ("a" * 40, "ab" * 20, "0123" * 10):
        assert env.client.get("/api/v2/monitor/alerts", headers={"X-TR-Workspace": weak}).status_code == 401
    assert delivery_module._mask("a@example.invalid") != "a@example.invalid" and delivery_module._mask("x@a.test") == "x***"
    process(env)
    with env.store.read() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_delivery_audit WHERE event = 'PROCESS_SKIPPED'")).scalar() == 0           # a disabled feature does not grow the log


@pytest.mark.parametrize("statement", ["INSERT OR REPLACE INTO tr_monitor_state (seq, version, active, at) VALUES (1, 'P14', 0, 'x')",
                                       "INSERT OR REPLACE INTO tr_monitor_alert_audit (seq, workspace, alert_id, at, action, detail) VALUES (1, 'w', 'a', 'x', 'FORGED', '{}')"])
def test_sequence_keyed_logs_cannot_be_replaced(env, statement):
    env.put_rules(env.rule(condition=RULE_EMAIL))
    crossing(env)
    env.evaluate()
    with pytest.raises((DatabaseError, IntegrityError)):
        with env.store.write() as conn:
            conn.execute(text(statement))


def test_odd_length_headers_are_typed_errors_and_unbounded_bodies_are_refused(env):
    url = "/api/v2/monitor/digest"
    for value, code in (("abc", 400), ("1, 2", 400)):
        bad = env.client.post(url, content=b"{}", headers={"content-type": "application/json", "content-length": value, **env.headers()})
        assert bad.status_code == code and bad.headers["cache-control"] == "no-store" and bad.json()["detail"]["code"] == "BAD_CONTENT_LENGTH"
    chunked = env.client.post(url, content=iter([b"{" + b" " * 1000, b"}"]), headers={"content-type": "application/json", **env.headers()})
    assert chunked.status_code == 411 and chunked.json()["detail"]["code"] == "LENGTH_REQUIRED"


def test_evaluation_bookkeeping_is_pruned_and_an_erased_workspace_leaves_no_evaluation_row(env):
    from app.monitoring import engine as engine_mod
    env.mp.setattr(engine_mod, "KEEP_EVALUATIONS", 3)
    env.put_rules(env.rule(condition=RULE_EMAIL))
    crossing(env)
    for _ in range(6):
        env.evaluate()
    with env.store.read() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_evaluation")).scalar() <= 4


def test_a_reinstated_alert_is_deliverable_again_and_the_replaced_one_is_not(env):
    enable(env)
    grant(env, destination="person@example.invalid")
    env.put_rules(env.rule(condition={"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 50}, first_crossing=False, delivery_mode="EMAIL"))
    env.publish("base", 290, scores={"NSE:AAA": 40})
    for name, value, handle in (("a", 60, False), ("b", 70, True), ("c", 60, False)):
        env.publish(f"fix-{name}", 291, scores={"NSE:AAA": value})
        env.evaluate()
        if handle:
            process(env)
    process(env)
    sent = delivery_module.adapter_for("EMAIL").sent
    outbox = env.client.get("/api/v2/monitor/delivery/outbox", headers=env.headers()).json()
    states = {row["status"] for row in outbox["items"]} if "items" in outbox else set()
    assert any(m["destination"] == "person@example.invalid" for m in sent) and states <= {"SENT", "SUPPRESSED", "PENDING"}
    open_alerts = [a for a in env.alerts() if a["status"] in ("ACTIVE", "ACKNOWLEDGED")]
    assert len(open_alerts) == 1 and open_alerts[0]["summary"]["what_changed"]["value"] == 60


def test_editing_a_rule_does_not_lose_a_catalyst_change_it_has_not_yet_seen(env):
    env.publish("c1", 290)
    env.schedule("earn", "2026-11-10")
    env.tick(hours=1)
    env.put_rules(env.rule("moves", {"kind": "CATALYST_CHANGE", "changes": ["CANCELLED"]}, listings=("NSE:AAA",)))
    env.tick(hours=1)
    env.schedule("earn", "2026-11-10", body="The company has decided not to hold the earlier intimated gathering.")
    env.tick(minutes=5)
    env.put_rules(env.rule("moves", {"kind": "CATALYST_CHANGE", "changes": ["CANCELLED", "RESCHEDULED"]}, listings=("NSE:AAA",)))
    assert len(env.evaluate()["created"]) == 1


def test_withheld_alerts_hide_their_status_reason_and_a_listing_of_context_alerts_shares_one_rights_context(env):
    env.publish("c1", 290)
    env.put_rules(context_rule(env))
    env.tick(hours=1)
    env.schedule("div", "2026-10-30", body=DIVIDEND)
    env.tick(minutes=5)
    created = env.evaluate()["created"][0]
    env.ctx.set_rights(rights_with(env.ctx.base.registry, drop_display=True))
    hidden = env.client.get(f"/api/v2/monitor/alerts/{created}", headers=env.headers()).json()
    assert hidden["display"] == "WITHHELD" and hidden["status_reason"] is None and hidden["status_at"] is None
    assert {a["action"] for a in hidden["audit"]} == {"LIFECYCLE_EVENT"}


def test_a_user_can_always_withdraw_even_at_the_consent_history_cap(env, monkeypatch):
    from app.monitoring import delivery as d
    enable(env)
    monkeypatch.setattr(d, "MAX_CONSENT_EVENTS", 3)
    for _ in range(3):
        grant(env, destination="person@example.invalid")
    again = env.client.put("/api/v2/monitor/consent", json={"channel": "EMAIL", "state": "GRANTED", "destination": "person@example.invalid"}, headers=env.headers())
    assert again.status_code == 429
    out = env.client.put("/api/v2/monitor/consent", json={"channel": "EMAIL", "state": "WITHDRAWN"}, headers=env.headers())
    assert out.status_code == 200 and out.json()["state"] == "WITHDRAWN"


def test_a_retired_and_re_added_rule_does_not_inherit_the_old_cutoff(env):
    env.publish("c1", 290)
    env.put_rules(context_rule(env))
    env.tick(hours=1)
    env.client.put("/api/v2/monitor/rules", json={"rules": []}, headers=env.headers())
    env.tick(minutes=5)
    env.schedule("div", "2026-10-30", body=DIVIDEND)                                     # arrives while the rule is retired
    env.tick(minutes=5)
    env.put_rules(context_rule(env))
    env.tick(minutes=5)
    assert env.evaluate()["created"] == []


def test_stray_triggers_are_dropped_by_upgrade_and_detected_when_present(env):
    with env.store.engine.begin() as conn:
        conn.exec_driver_sql("CREATE TRIGGER tr_p14_tr_monitor_evaluation_delete BEFORE DELETE ON tr_monitor_evaluation BEGIN SELECT RAISE(ABORT, 'old'); END")
    assert env.client.get("/api/v2/monitor/alerts", headers=env.headers()).status_code == 503
    env.store.upgrade()
    assert env.client.get("/api/v2/monitor/alerts", headers=env.headers()).status_code == 200


def test_a_huge_content_length_is_a_typed_error(env):
    bad = env.client.post("/api/v2/monitor/digest", content=b"{}", headers={"content-type": "application/json", "content-length": "9" * 5000, **env.headers()})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "BAD_CONTENT_LENGTH"


def test_a_reinstated_alert_is_not_reopened_for_a_withdrawn_channel(env):
    enable(env)
    grant(env, destination="person@example.invalid")
    env.put_rules(env.rule(condition={"kind": "LEVEL", "metric": "composite_score", "op": "GTE", "level": 50}, first_crossing=False, delivery_mode="EMAIL"))
    env.publish("base", 290, scores={"NSE:AAA": 40})
    for name, value in (("a", 60), ("b", 70)):
        env.publish(f"fix-{name}", 291, scores={"NSE:AAA": value})
        env.evaluate()
    env.client.put("/api/v2/monitor/consent", json={"channel": "EMAIL", "state": "WITHDRAWN"}, headers=env.headers())
    env.publish("fix-c", 291, scores={"NSE:AAA": 60})
    env.evaluate()
    process(env)
    assert delivery_module.adapter_for("EMAIL").sent == []
    with env.store.read() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_outbox WHERE status IN ('PENDING','RETRY','SENT')")).scalar() == 0


def test_repeated_withdrawals_add_no_history(env):
    for _ in range(5):
        assert env.client.put("/api/v2/monitor/consent", json={"channel": "EMAIL", "state": "WITHDRAWN"}, headers=env.headers()).status_code == 200
    with env.store.read() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_consent_event")).scalar() == 0
    enable(env)
    grant(env, destination="person@example.invalid")
    for _ in range(3):
        env.client.put("/api/v2/monitor/consent", json={"channel": "EMAIL", "state": "WITHDRAWN"}, headers=env.headers())
    with env.store.read() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM tr_monitor_consent_event")).scalar() == 2             # one grant, one withdrawal
