"""Hand-calculated P07 synthetic-only, denominator and point-in-time cases."""
from datetime import date, timedelta
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update

from app.analytics.contracts import MarketEnvelope
from app.analytics.service import intelligence
from app.main import app
from app.scans.generations import GenerationStore, artifacts, runs
from app.serving.service import ServingError


SESSIONS = [date(2025, 1, 1) + timedelta(days=i) for i in range(370)
            if (date(2025, 1, 1) + timedelta(days=i)).weekday() < 5]
OWNER = "p07-fixture"


@pytest.fixture
def store(tmp_path, monkeypatch):
    db = tmp_path / "fixture.sqlite"
    engine = create_engine(f"sqlite:///{db}")
    store = GenerationStore(engine, tmp_path / "private")
    store.upgrade()
    monkeypatch.setenv("TR_SERVING_FIXTURE_MODE", "1")
    monkeypatch.setenv("TR_SERVING_DB_PATH", str(db))
    monkeypatch.setenv("TR_SERVING_PRIVATE_ROOT", str(tmp_path / "private"))
    yield store
    engine.dispose()


def publish(store, name, *, ids=None, expected=None, missing=(), direction=1, at=255,
            evidence=True, vintage="classification-v1", sector_name="Technology", benchmark=None,
            chart_transform=None, evidence_transform=None, scores=None):
    ids = list(ids if ids is not None else [f"NSE:{i:03d}" for i in range(10)])
    expected = list(expected if expected is not None else ids)
    session = SESSIONS[at]
    run = store.create_run(idempotency_key=name, owner_id=OWNER,
        universe_revision_id=name, session_date=session,
        expected_listings=tuple(expected), provider_vintages={"fixture": "p07"})
    store.transition(run, OWNER, "INGESTING")
    store.transition(run, OWNER, "CALCULATING")
    for key in expected:
        store.record_member(run, OWNER, key, "VALID" if key in ids else "INELIGIBLE", "INSUFFICIENT_FIXTURE_HISTORY")
        if key in ids:
            store.record_factor(run, OWNER, key, "momentum", "VALID")
    store.transition(run, OWNER, "STAGING")
    for key in ids:
        bars = [{"session_date": day.isoformat(), "close": 500 + direction * i,
                 "high": 501 + direction * i, "low": 499 + direction * i,
                 "volume": 200 if i == at else 100}
                for i, day in enumerate(SESSIONS[:at + 1])]
        if key in missing:
            bars = []
        if chart_transform:
            bars = chart_transform(key, bars)
        store.stage_payload(run, OWNER, key, {"listing_id": key, "ticker": key,
            "sector": "unversioned raw sector must not be trusted", "composite_score": scores.get(key) if scores is not None else 80,
            "rs_rank": 75, "rights_mode": "SYNTHETIC_ONLY", "chart": bars})
    if evidence:
        value = {"schema_version": "P07_EVIDENCE_V1", "rights_mode": "SYNTHETIC_ONLY",
            "market": "NSE", "currency": "INR", "calendar_version": "fixture-calendar-v1",
            "sessions": [day.isoformat() for day in SESSIONS[:at + 1]],
            "classification_version": vintage,
            "classifications": {key: {"sector_id": "TECH", "name": sector_name} for key in ids}}
        if evidence_transform:
            evidence_transform(value)
        store.stage_artifact(run, OWNER, "p07/evidence.json", json.dumps(value).encode())
    if benchmark:
        store.stage_artifact(run, OWNER, "p07/benchmark.json", json.dumps(benchmark).encode())
    store.stage_artifact(run, OWNER, "fixture.json", b"{}")
    store.validate(run, OWNER)
    return store.publish(run, OWNER, expected_pointer_version=store.pin().pointer_version)


def get(store, pin, previous=None):
    result = intelligence(store, pin.scan_run_id, pin.manifest_digest,
        previous.scan_run_id if previous else None, previous.manifest_digest if previous else None)
    MarketEnvelope.model_validate(result)
    return result["data"]


def metrics(data):
    return {row["metric"]: row for row in data["breadth"]}


@pytest.mark.parametrize("direction", [1, -1, 0])
def test_all_up_down_unchanged_golden(store, direction):
    data = get(store, publish(store, str(direction), direction=direction))
    rows = metrics(data)
    for metric in ("ADVANCERS", "ABOVE_MA50", "ABOVE_MA200", "HIGH_52W"):
        assert rows[metric]["numerator"] == (10 if direction == 1 or (metric == "HIGH_52W" and direction == 0) else 0)
    assert rows["DECLINERS"]["value"] == (1 if direction == -1 else 0)
    assert rows["LOW_52W"]["value"] == (1 if direction <= 0 else 0)
    assert rows["VOLUME_PARTICIPATION"]["value"] == 1
    assert data["regime"]["label"] == ("BROAD_PARTICIPATION" if direction == 1 else "NARROW_PARTICIPATION")
    assert data["sectors"][0]["metrics"]["turnover_20_sessions"]["sample_size"] == 10
    assert data["sectors"][0]["median_composite_score"] == 80
    assert data["sectors"][0]["listing_ids"] == [f"NSE:{i:03d}" for i in range(10)]
    assert data["export"]["allowed"] is False
    for row in rows.values():
        assert row["denominator"] + row["excluded_count"] == 10
        assert sum(row["excluded_reasons"].values()) == row["excluded_count"]


@pytest.mark.parametrize("count", [0, 1])
def test_empty_and_one_member_suppression(store, count):
    data = get(store, publish(store, f"size-{count}", ids=[f"NSE:{i}" for i in range(count)]))
    for row in data["breadth"]:
        assert row["value"] is None
        assert row["denominator"] == count
        assert row["state"] == ("SUPPRESSED" if count else "UNAVAILABLE")
    assert data["regime"]["state"] == "UNAVAILABLE"


def test_99_percent_missing_includes_scan_dispositions(store):
    expected = [f"NSE:{i}" for i in range(100)]
    data = get(store, publish(store, "99missing", ids=expected[:1], expected=expected))
    for row in data["breadth"]:
        assert (row["denominator"], row["excluded_count"], row["value"]) == (1, 99, None)
        assert row["numerator"] == (0 if row["metric"] in {"DECLINERS", "LOW_52W"} else 1)
        assert row["excluded_reasons"] == {"SCAN_INELIGIBLE": 99}
        assert "BELOW_MINIMUM_COVERAGE" in row["reasons"]


def test_missing_charts_unversioned_classification_and_no_benchmark(store):
    data = get(store, publish(store, "no-evidence", evidence=False))
    assert data["session_status"] == "UNVERIFIED"
    assert data["benchmark"]["state"] == "UNAVAILABLE"
    assert data["sectors"][0]["sector_id"] == "UNKNOWN"
    assert data["sectors"][0]["listing_ids"] == [f"NSE:{i:03d}" for i in range(10)]
    assert data["sectors"][0]["leadership_rank"] is None
    assert all(row["value"] is None for row in data["breadth"])


def test_exact_coverage_threshold_and_missing_session_not_forward_filled(store):
    ids = [f"NSE:{i:03d}" for i in range(10)]
    data = get(store, publish(store, "half", missing=ids[:5]))
    assert metrics(data)["ADVANCERS"]["value"] == 1
    assert metrics(data)["ADVANCERS"]["denominator"] == 5
    data = get(store, publish(store, "below-half", missing=ids[:6]))
    assert metrics(data)["ADVANCERS"]["value"] is None
    data = get(store, publish(store, "gap", chart_transform=lambda key, bars: bars[:-2] + bars[-1:]))
    assert metrics(data)["ADVANCERS"]["denominator"] == 0
    assert metrics(data)["ADVANCERS"]["excluded_reasons"] == {"MISSING_SESSION_BAR": 10}


@pytest.mark.parametrize("mutation", ["all_highs_below_close", "low_above_close", "open_above_high", "open_below_low", "negative_optional_open"])
def test_impossible_supplied_ohlc_excludes_every_metric(store, mutation):
    def impossible(key, bars):
        if mutation == "all_highs_below_close":
            return [{**bar, "high": 1, "low": 0.5} for bar in bars]
        last = bars[-1]
        if mutation == "low_above_close":
            last.update(low=last["close"] + 0.5)
        elif mutation == "open_above_high":
            last.update(open=last["high"] + 1)
        elif mutation == "open_below_low":
            last.update(open=last["low"] - 1)
        else:
            last.update(open=-1)
        return bars
    data = get(store, publish(store, mutation, chart_transform=impossible))
    for row in data["breadth"]:
        assert row["denominator"] == 0
        assert row["value"] is None and row["state"] == "UNAVAILABLE"
        assert row["excluded_reasons"] == {"INVALID_OHLC": 10}
    assert data["regime"]["state"] == "UNAVAILABLE"
    assert all(value["value"] is None for key, value in data["sectors"][0]["metrics"].items()
               if key in {"volatility_20_sessions", "turnover_20_sessions"})


@pytest.mark.parametrize("offset,excluded", [(251, True), (0, True), (252, False)])
def test_52_week_window_checks_first_and_last_included_candle(store, offset, excluded):
    def bad_at_boundary(key, bars):
        bars[255 - offset].update(high=1, low=0.5)
        return bars
    data = get(store, publish(store, f"52w-boundary-{offset}", chart_transform=bad_at_boundary))
    for metric in ("HIGH_52W", "LOW_52W"):
        row = metrics(data)[metric]
        assert row["denominator"] == (0 if excluded else 10)
        assert row["excluded_reasons"] == ({"INVALID_OHLC": 10} if excluded else {})
        assert row["state"] == ("UNAVAILABLE" if excluded else "AVAILABLE")


def test_churn_and_jointly_eligible_metric_cohort(store):
    old_ids = [f"NSE:{i:03d}" for i in range(10)]
    new_ids = [f"NSE:{i:03d}" for i in range(2, 12)]
    first = publish(store, "before", ids=old_ids, at=254, direction=-1, missing=old_ids[2:3])
    second = publish(store, "after", ids=new_ids, direction=1, missing=new_ids[1:2])
    data = get(store, second)  # auto-select nearest prior publication
    comp = data["comparison"]
    assert comp["scan_run_id"] == first.scan_run_id
    assert (comp["common_count"], comp["added_count"], comp["removed_count"]) == (8, 2, 2)
    adv = next(row for row in comp["breadth"] if row["metric"] == "ADVANCERS")
    assert adv["current"]["denominator"] == adv["previous"]["denominator"] == 6
    assert adv["current"]["excluded_count"] == 2
    assert adv["change"] == 1
    assert data["comparison"] == get(store, second, first)["comparison"]
    # A pointer replacement must never change the requested current generation.
    publish(store, "replacement", ids=["NSE:replacement"])
    assert get(store, second, first)["comparison"] == comp


def test_expected_membership_tamper_cannot_change_pinned_comparable_cohort(store):
    ids = [f"NSE:{i:03d}" for i in range(10)]
    expected = ids + [f"NSE:excluded-{i}" for i in range(10)]
    first = publish(store, "cohort-before", ids=ids, expected=expected, at=254)
    second = publish(store, "cohort-after", ids=ids, expected=expected)
    assert get(store, second, first)["comparison"]["common_count"] == 20
    changed = sorted(ids + expected[10:19] + ["NSE:forged-excluded"])
    with store.engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.scan_run_id == first.scan_run_id).values(expected_json=json.dumps(changed)))
    with pytest.raises(ServingError, match="INVALID_EXPECTED_UNIVERSE"):
        get(store, second, first)


def test_sector_rename_and_classification_vintage_suppress_changes(store):
    old = publish(store, "old-sector", at=254, vintage="v1", sector_name="IT")
    new = publish(store, "new-sector", vintage="v2", sector_name="Technology")
    data = get(store, new, old)
    assert data["sectors"][0]["name"] == "Technology"
    assert not data["comparison"]["classification_comparable"]
    assert data["comparison"]["sector_changes"] == []
    assert data["comparison"]["classification_revisions"] == [{
        "sector_id": "TECH", "previous_name": "IT", "name": "Technology",
        "previous_classification_version": "v1", "classification_version": "v2",
        "status": "UNVERIFIED_ID_CONTINUITY"}]
    assert data["comparison"]["breadth"][0]["change"] == 0


def test_eligibility_changes_do_not_masquerade_as_constituent_churn(store):
    expected = [f"NSE:{i:03d}" for i in range(10)]
    first = publish(store, "eligibility-before", ids=expected[:5], expected=expected, at=254)
    second = publish(store, "eligibility-after", ids=expected[5:], expected=expected)
    comp = get(store, second, first)["comparison"]
    assert (comp["common_count"], comp["added_count"], comp["removed_count"]) == (10, 0, 0)
    for row in comp["breadth"]:
        assert row["current"]["denominator"] == row["previous"]["denominator"] == 0
        assert row["current"]["excluded_count"] == 10
        assert row["change"] is None


def test_sector_score_change_uses_joint_valid_members_and_full_common_coverage(store):
    ids = [f"NSE:{i:03d}" for i in range(10)]
    old_scores = {key: 20 if i < 7 else None for i, key in enumerate(ids)}
    new_scores = {key: 80 if i >= 3 else None for i, key in enumerate(ids)}
    first = publish(store, "score-before", at=254, scores=old_scores)
    second = publish(store, "score-after", scores=new_scores)
    data = get(store, second, first)
    # Each unpaired snapshot has 70% valid scores, but joint support is only 40%.
    assert data["sectors"][0]["median_composite_score"] == 80
    changes = data["comparison"]["sector_changes"]
    assert changes[0]["common_count"] == 10
    assert changes[0]["median_score_change"] is None
    assert changes[0]["leadership_rank_change"] is None


def test_tied_sector_ranks_and_unknown_classification(store):
    def classify(value):
        for i, key in enumerate(value["classifications"]):
            value["classifications"][key] = {"sector_id": "A" if i < 5 else "B", "name": "A" if i < 5 else "B"}
    data = get(store, publish(store, "tie", evidence_transform=classify))
    assert [row["leadership_rank"] for row in data["sectors"]] == [1, 1]
    data = get(store, publish(store, "unknown", evidence_transform=lambda value: value.update(classifications={})))
    assert data["sectors"][0]["sector_id"] == "UNKNOWN"


def test_sector_member_ids_follow_pinned_classification_not_p05_raw_labels(store):
    ids = [f"NSE:{i:03d}" for i in reversed(range(12))]
    def classify(value):
        value["classifications"] = {
            key: {"sector_id": "TECH" if int(key[-3:]) < 5 else "FIN", "name": "Technology" if int(key[-3:]) < 5 else "Finance"}
            for key in ids if int(key[-3:]) < 10}
    data = get(store, publish(store, "canonical-vs-raw-label", ids=ids, evidence_transform=classify))
    sectors = {row["sector_id"]: row for row in data["sectors"]}
    assert sectors["TECH"]["name"] == "Technology"
    assert sectors["TECH"]["listing_ids"] == [f"NSE:{i:03d}" for i in range(5)]
    assert sectors["FIN"]["listing_ids"] == [f"NSE:{i:03d}" for i in range(5, 10)]
    assert sectors["UNKNOWN"]["listing_ids"] == ["NSE:010", "NSE:011"]
    # Every payload is assigned once; raw P05 sector labels are deliberately different.
    all_members = [key for row in data["sectors"] for key in row["listing_ids"]]
    assert sorted(all_members) == sorted(ids)
    assert len(all_members) == len(set(all_members))
    assert all(len(row["listing_ids"]) == row["member_count"] for row in data["sectors"])


def benchmark_fixture(index="NIFTY_500", at=255):
    return {"schema_version": "P07_BENCHMARK_V1", "rights_mode": "SYNTHETIC_ONLY",
        "listing_or_index_id": index, "source": "SYNTHETIC_FIXTURE", "market": "NSE", "currency": "INR",
        "session_date": SESSIONS[at].isoformat(), "previous_session_date": SESSIONS[at - 1].isoformat(),
        "close": 110, "previous_close": 100}


@pytest.mark.parametrize("index,basis", [("NIFTY_500", "EXACT_INDEX"), ("^NSEI", "INDEX_PROXY")])
def test_benchmark_actual_identity_versus_proxy_and_weekend_alignment(store, index, basis):
    # Choose a Monday: immediately previous trading session is Friday.
    at = next(i for i in range(252, len(SESSIONS)) if SESSIONS[i].weekday() == 0)
    data = get(store, publish(store, index, at=at, benchmark=benchmark_fixture(index, at)))
    b = data["benchmark"]
    assert b["quality"] == "ALIGNED" and b["basis"] == basis
    assert b["return_fraction"] == pytest.approx(0.1)
    assert "synthetic fixture" in b["label"]
    assert (date.fromisoformat(str(b["session_date"])) - date.fromisoformat(str(b["previous_session_date"])) ).days == 3


@pytest.mark.parametrize("mutation,quality", [("gap", "SESSION_GAP"), ("denied", "RIGHTS_BLOCKED"), ("currency", "INVALID_EVIDENCE"), ("zero", "INVALID_EVIDENCE"), ("boolean", "INVALID_EVIDENCE"), ("overflow", "INVALID_EVIDENCE")])
def test_benchmark_gap_denial_wrong_currency_zero_close(store, mutation, quality):
    b = benchmark_fixture()
    if mutation == "gap":
        b["previous_session_date"] = SESSIONS[250].isoformat()
    elif mutation == "denied":
        b["rights_mode"] = "UNKNOWN"
    elif mutation == "currency":
        b["currency"] = "USD"
    elif mutation == "zero":
        b["previous_close"] = 0
    elif mutation == "boolean":
        b["close"] = True
    else:
        b.update(close=1e308, previous_close=1e-308)
    result = get(store, publish(store, mutation, benchmark=b))["benchmark"]
    assert result["quality"] == quality
    assert result["state"] == "UNAVAILABLE" and result["return_fraction"] is None


def test_explicit_holiday_does_not_fabricate_prices(store):
    def holiday(value):
        value["closed_dates"] = [value["sessions"].pop()]
    data = get(store, publish(store, "holiday", evidence_transform=holiday, benchmark=benchmark_fixture()))
    assert data["session_status"] == "CLOSED"
    assert all(row["value"] is None and row["denominator"] == 0 for row in data["breadth"])
    assert data["benchmark"]["return_fraction"] is None


@pytest.mark.parametrize("mutation,code", [("future", "FUTURE_CALENDAR_EVIDENCE"), ("duplicate", "INVALID_ANALYTICS_EVIDENCE"), ("denied", "INVALID_ANALYTICS_EVIDENCE")])
def test_invalid_calendar_evidence_fails_closed(store, mutation, code):
    def mutate(value):
        if mutation == "future":
            value["sessions"].append(SESSIONS[256].isoformat())
        elif mutation == "duplicate":
            value["sessions"].append(value["sessions"][-1])
        else:
            value["rights_mode"] = "UNKNOWN"
    pin = publish(store, mutation, evidence_transform=mutate)
    with pytest.raises(ServingError, match=code):
        get(store, pin)


def test_pinned_integrity_and_invalid_comparison_rejected(store):
    first = publish(store, "first", at=254)
    second = publish(store, "second")
    with pytest.raises(ServingError, match="COMPARISON_REQUIRES_EARLIER_SESSION"):
        get(store, first, second)
    with pytest.raises(ServingError, match="COMPARISON_PIN_REQUIRED"):
        intelligence(store, second.scan_run_id, second.manifest_digest, first.scan_run_id)
    with pytest.raises(ServingError, match="GENERATION_INTEGRITY_FAILED"):
        intelligence(store, second.scan_run_id, "0" * 64)
    with store.engine.begin() as conn:
        conn.execute(update(artifacts).where(artifacts.c.scan_run_id == second.scan_run_id,
            artifacts.c.path == "p07/evidence.json").values(content=b"{}"))
    with pytest.raises(ServingError, match="GENERATION_INTEGRITY_FAILED"):
        get(store, second)


def test_api_p05_envelope_errors_default_deny_and_no_export_route(store, monkeypatch, tmp_path):
    client = ops_client(app, tmp_path, monkeypatch)
    pin = publish(store, "api")
    params = {"scan_run_id": pin.scan_run_id, "manifest_sha256": pin.manifest_digest}
    response = client.get("/api/v2/market/intelligence", params=params)
    assert response.status_code == 200
    MarketEnvelope.model_validate(response.json())
    assert response.json()["schema_version"] == "P05_V1"
    assert response.json()["rights_mode"] == "SYNTHETIC_ONLY"
    assert client.get("/api/v2/market/intelligence").json()["detail"]["code"] == "INVALID_QUERY"
    assert client.get("/api/v2/market/intelligence.csv", params=params).status_code == 404
    monkeypatch.delenv("TR_SERVING_FIXTURE_MODE")
    denied = client.get("/api/v2/market/intelligence", params=params)
    assert denied.status_code == 403 and denied.json()["detail"]["code"] == "RIGHTS_BLOCKED"
    assert "/api/sectors" in app.openapi()["paths"]


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
