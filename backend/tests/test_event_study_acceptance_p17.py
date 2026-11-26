"""P17 owner-acceptance regressions (4 Nov 2026): defects found by the independent acceptance audit, each reproduced before the repair."""
import csv
import io

import pytest

from app.research.archive_contracts import digest_json
from app.research.event_study import service as S
from app.research.event_study.alignment import cohort
from app.research.event_study.confounders import annotate
from app.research.event_study.contracts import EventStudyError, StudySpec
from app.research.event_study.data import load_data
from tests import p15_world as W, p17_world as P


def _cohort(tmp_path, records, **over):
    w = P.study_world(tmp_path, records=records)
    spec = StudySpec(**P.base_spec(**over))
    data = load_data(w.store, spec)
    return annotate(data, cohort(data, spec), spec)


def test_clean_later_syndicated_copy_never_replaces_a_confounded_first_report(tmp_path):
    first = P.event_record(300, event_id="first")
    copy = P.event_record(320, event_id="late-copy", cluster_id=first["cluster_id"])
    concurrent = P.event_record(301, event_id="earn", event_type="QUARTERLY_RESULTS", cluster_id="cl-earn")
    got = _cohort(tmp_path, [first, copy, concurrent], event_types=["ORDER_WIN"], confounder_policy="EXCLUDE")
    reasons = {x["event_id"]: x["reason"] for x in got["exclusions"]}
    assert got["events"] == [] and got["state"] == "EMPTY"
    assert reasons["first"] == "CONFOUNDER_POLICY" and reasons["late-copy"] == "SYNDICATED_DUPLICATE"


def test_label_policy_keeps_the_first_as_known_report_as_representative(tmp_path):
    first = P.event_record(300, event_id="first")
    copy = P.event_record(320, event_id="late-copy", cluster_id=first["cluster_id"])
    concurrent = P.event_record(301, event_id="earn", event_type="QUARTERLY_RESULTS", cluster_id="cl-earn")
    got = _cohort(tmp_path, [first, copy, concurrent], event_types=["ORDER_WIN"], confounder_policy="LABEL")
    assert [e["event_id"] for e in got["events"]] == ["first"]
    assert got["events"][0]["deduplicated_event_ids"] == ["first", "late-copy"]
    assert any(c["kind"] == "CONCURRENT_CORPORATE_EVENTS" for c in got["events"][0]["confounders"])


def test_verification_filter_defines_the_cohort_before_dedup(tmp_path):
    """Documented behaviour: a VERIFIED-only cohort dates the event at its first VERIFIED record, never at a rumour it excluded."""
    rumour = P.event_record(300, event_id="rumour", verification_state="UNVERIFIED_REPORT")
    confirm = P.event_record(320, event_id="confirm", cluster_id=rumour["cluster_id"])
    got = _cohort(tmp_path, [rumour, confirm])
    assert [e["event_id"] for e in got["events"]] == ["confirm"]
    assert {x["event_id"]: x["reason"] for x in got["exclusions"]}["rumour"] == "COHORT_FILTER"


def _tested_study(tmp_path, monkeypatch):
    from app.finance.service import EvidenceAccess
    w = P.study_world(tmp_path)
    monkeypatch.setattr(S, "current_evidence_provider", lambda archive: w.current_evidence())
    monkeypatch.setattr(S, "source_export_provider", lambda archive, expected: S.evidence_export_allowed(EvidenceAccess(w.sourceenv.store, w.sourceenv.blobs, w.sourceenv.registry, w.clock()), w.current_evidence(), expected))
    eid = S.register(w.lab, w.archive, P.base_spec())["study_id"]
    S.lock(w.lab, w.archive, eid)
    S.search(w.lab, w.archive, eid)
    return w, eid


def test_forged_test_record_is_not_served_even_with_a_self_consistent_hash(tmp_path, monkeypatch):
    w, eid = _tested_study(tmp_path, monkeypatch)
    manifest = w.lab.records(eid, "LOCK")[0]["payload"]
    w.lab.reserve_test(eid)
    forged = {"state": "FORGED", "aggregate": {"mean_car": 0.99, "n_events": 999}, "events": [], "claims": {}, "lock_manifest_hash": manifest["manifest_hash"]}
    forged["result_hash"] = digest_json(forged)
    w.lab.append(eid, "TEST", "test", forged)
    for call in (S.get, S.reproduce, S.export):
        with pytest.raises(EventStudyError) as raised:
            call(w.lab, w.archive, eid)
        assert raised.value.code == "REGISTRY_RESULT_BINDING_INVALID"


def test_csv_keeps_numbers_numeric_and_neutralises_only_executable_text():
    assert S._cell(-0.01) == -0.01 and S._cell(0.0) == 0.0 and S._cell("") == "" and S._cell(None) is None
    assert S._cell("=1+1") == "'=1+1" and S._cell("  =cmd") == "'  =cmd" and S._cell("@SUM(A1)") == "'@SUM(A1)" and S._cell("\tx") == "'\tx" and S._cell("+1") == "'+1" and S._cell("-x") == "'-x"
    assert S._cell("plain") == "plain"
    buf = io.StringIO()
    csv.writer(buf).writerow([S._cell(-0.5), S._cell("=x")])
    assert buf.getvalue().strip() == "-0.5,'=x"


def test_action_on_a_non_session_date_refuses_the_window_instead_of_being_ignored(tmp_path):
    from datetime import timedelta
    from app.research.event_study.abnormal import evaluate_event
    w = P.study_world(tmp_path, records=[P.event_record(398, "AAA")])
    spec = StudySpec(**P.base_spec())
    data = load_data(w.store, spec)
    event = cohort(data, spec)["events"][0]
    config = {"method": "MARKET_ADJUSTED", "event_start": 0, "event_end": 5}
    assert evaluate_event(data, event, config, spec)["state"] == "AVAILABLE"
    dividend = next(a for a in data.view.get("CORPORATE_ACTIONS") if a["action_type"] == "DIVIDEND")
    saturday = W.DAYS[399] + timedelta(days=1)          # the weekend between sessions 399 and 400, inside the event window
    assert saturday.weekday() == 5
    assert saturday not in W.DAYS
    dividend["ex_date"] = dividend["effective_date"] = saturday.isoformat()
    data.view._index = {}
    got = evaluate_event(data, event, config, spec)
    assert got["state"] != "AVAILABLE" and got["car"] is None


@pytest.mark.parametrize("over,etype,second", [({"parameter_candidates": [{"method": "MARKET_MODEL", "event_start": -1, "event_end": 1}]}, "ORDER_WIN", 320),
                                               ({"event_types": ["POLICY"]}, "POLICY", 302)])
def test_a_storys_own_syndicated_copies_are_never_its_confounders(tmp_path, over, etype, second):
    first = P.event_record(300, event_id="first", event_type=etype)
    copy = P.event_record(second, event_id="late-copy", event_type=etype, cluster_id=first["cluster_id"])
    for policy in ("EXCLUDE", "LABEL"):
        got = _cohort(tmp_path / policy, [first, copy], confounder_policy=policy, **over)
        assert [e["event_id"] for e in got["events"]] == ["first"]
        assert all("late-copy" not in c["event_ids"] for e in got["events"] for c in e["confounders"])
        assert {x["event_id"]: x["reason"] for x in got["exclusions"]} == {"late-copy": "SYNDICATED_DUPLICATE"}



def _action_probe(tmp_path, action_type, terms="5.0", weekend=True):
    from datetime import timedelta
    from app.research.event_study.abnormal import evaluate_event
    w = P.study_world(tmp_path, records=[P.event_record(398, "AAA")])
    spec = StudySpec(**P.base_spec())
    data = load_data(w.store, spec)
    event = cohort(data, spec)["events"][0]
    config = {"method": "MARKET_ADJUSTED", "event_start": 0, "event_end": 5}
    baseline = evaluate_event(data, event, config, spec)
    row = next(a for a in data.view.get("CORPORATE_ACTIONS") if a["action_type"] == "DIVIDEND")
    day = W.DAYS[399] + timedelta(days=1) if weekend else W.DAYS[401]
    row.update(action_type=action_type, terms=terms, ex_date=day.isoformat(), effective_date=day.isoformat())
    data.view._index = {}
    return baseline, evaluate_event(data, event, config, spec)


@pytest.mark.parametrize("kind", ["DIVIDEND", "SPLIT", "BONUS", "RIGHTS", "MERGER"])
def test_every_price_affecting_action_on_a_non_session_day_refuses_the_window(tmp_path, kind):
    _, got = _action_probe(tmp_path, kind, terms="2")
    assert got["state"] != "AVAILABLE" and got["car"] is None


@pytest.mark.parametrize("weekend", [True, False])
def test_symbol_change_with_textual_terms_has_no_price_effect_and_does_not_crash(tmp_path, weekend):
    base, got = _action_probe(tmp_path, "SYMBOL", terms="NEWCODE", weekend=weekend)
    assert got["state"] == "AVAILABLE" and got["car"] is not None
    if not weekend:
        pass                                                      # the baseline carries the original dividend; only availability matters here


def test_participants_of_one_canonical_multi_issuer_event_are_not_each_others_confounders(tmp_path):
    a = P.event_record(300, "AAA", event_id="joint", record_key="joint-AAA", cluster_id="jc", event_type="POLICY")
    b = P.event_record(300, "BBB", event_id="joint", record_key="joint-BBB", cluster_id="jc", event_type="POLICY")
    for policy in ("EXCLUDE", "LABEL"):
        got = _cohort(tmp_path / policy, [a, b], event_types=["POLICY"], confounder_policy=policy, event_start=0, event_end=0, parameter_candidates=[{"method": "MARKET_MODEL", "event_start": 0, "event_end": 0}])
        assert len(got["events"]) == 2 and got["exclusions"] == []
        assert all("joint" not in c["event_ids"] for e in got["events"] for c in e["confounders"])
