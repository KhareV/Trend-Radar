"""P01 full-app v1/v2 API parity against a disposable synthetic database.

The safety environment is set before importing app.main. No scan POST or
provider transport is invoked by this module.
"""
from __future__ import annotations

import json
import os
import sys
import types
from datetime import date, datetime, timedelta
from pathlib import Path

os.environ["AUTO_SCAN_ON_STARTUP"] = "false"
os.environ["DISABLE_SCHEDULER"] = "1"

from fastapi.testclient import TestClient
import pandas as pd
from sqlalchemy import create_engine, text

from app import database
from app.main import app
from app.data.membership import import_legacy_file


def _client_with_rows(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'api-contract.sqlite'}",
                           connect_args={"check_same_thread": False})
    database._ensure_schema(engine)
    monkeypatch.setattr(database, "_engine", engine)
    today = date(2024, 1, 2)
    with engine.begin() as connection:
        connection.execute(database.scan_results.insert(), [
            {"ticker": "AAA.NS", "scan_date": today, "name": "Synthetic Alpha",
             "sector": "Synthetic Tech", "last_price": 120.0,
             "composite_score": 90.0, "rs_rank": 85.0,
             "trend_template_pass": True, "vcp_detected": True,
             "sparkline_json": "[100,120]", "top_factors_json": "[]"},
            {"ticker": "BBB.NS", "scan_date": today, "name": "Synthetic Beta",
             "sector": "Synthetic Finance", "last_price": 80.0,
             "composite_score": 60.0, "rs_rank": 55.0,
             "trend_template_pass": False, "vcp_detected": False,
             "sparkline_json": "[80]", "top_factors_json": "[]"},
        ])
        connection.execute(database.scan_log.insert().values(
            started_at=datetime.utcnow() - timedelta(minutes=1),
            finished_at=datetime.utcnow(), tickers_scanned=2,
            status="completed", error_message=None))
    return engine


def test_complete_app_openapi_and_route_registration():
    paths = app.openapi()["paths"]
    required = {
        "/health", "/api/leaderboard", "/api/sectors", "/api/scan/status",
        "/api/config", "/api/stock/{ticker}", "/api/stock/{ticker}/chart",
        "/api/v2/identity/universe",
    }
    assert required.issubset(paths)
    assert set(paths["/api/scan"]) == {"post"}
    assert set(paths["/api/scan/status"]) == {"get"}
    assert set(paths["/api/v2/identity/universe"]) == {"get"}
    assert len(json.dumps(app.openapi())) > 1000
    # FastAPI 0.162 retains included routers as wrappers until schema/runtime
    # resolution; inspect their source routes too when checking collisions.
    routes = [nested for route in app.routes
              for nested in (getattr(route, "original_router", None).routes
                             if getattr(route, "original_router", None) else (route,))]
    registrations = [(route.path, method) for route in routes
                     for method in (getattr(route, "methods", None) or ())]
    assert len(registrations) == len(set(registrations))
    assert ("/api/v2/identity/universe", "GET") in registrations
    assert ("/api/v2/market/session-quality", "GET") in registrations


def test_v1_health_leaderboard_sectors_status_config_and_detail(tmp_path, monkeypatch):
    engine = _client_with_rows(tmp_path, monkeypatch)
    try:
        with ops_client(app, tmp_path, monkeypatch) as client:
            health = client.get("/health")
            assert health.status_code == 200 and health.json() == {"status": "ok"}

            leaderboard = client.get("/api/leaderboard")
            assert leaderboard.status_code == 200
            rows = leaderboard.json()
            assert [row["ticker"] for row in rows] == ["AAA.NS", "BBB.NS"]
            assert rows[0]["sparkline"] == [100, 120]
            assert rows[0]["scan_date"] == "2024-01-02"
            assert client.get("/api/leaderboard", params={"sector": "Synthetic Tech"}).json()[0]["ticker"] == "AAA.NS"
            assert [row["ticker"] for row in client.get("/api/leaderboard", params={
                "trend_template": "true", "limit": 1}).json()] == ["AAA.NS"]
            assert client.get("/api/leaderboard", params={"limit": 501}).status_code == 422
            assert client.get("/api/leaderboard", params={"order": "invalid"}).status_code == 422

            sectors = client.get("/api/sectors")
            assert sectors.status_code == 200
            assert sectors.json() == ["Synthetic Finance", "Synthetic Tech"]

            status = client.get("/api/scan/status")
            assert status.status_code == 200
            assert status.json()["status"] == "completed"
            assert status.json()["has_data"] is True
            assert status.json()["is_running"] is False
            assert status.json()["server_time"].endswith("Z")

            config = client.get("/api/config")
            assert config.status_code == 200
            assert {"universe", "signal_weights", "rs_return_weights"}.issubset(config.json())

            stock = client.get("/api/stock/aaa.ns")
            assert stock.status_code == 200
            detail = stock.json()
            assert detail["ticker"] == "AAA.NS"
            assert detail["sparkline"] == [100, 120]
            assert detail["top_factors"] == []
            assert {"entry_signal", "trend_template_criteria", "rsi_read"}.issubset(detail)
            missing = client.get("/api/stock/MISSING.NS")
            assert missing.status_code == 404 and missing.json()["detail"]["code"] == "NOT_FOUND"
    finally:
        engine.dispose()


def test_v1_chart_stub_and_v2_rights_universe(tmp_path, monkeypatch):
    engine = _client_with_rows(tmp_path, monkeypatch)

    def fake_prices(ticker):
        if ticker != "AAA.NS":
            return pd.DataFrame()
        return pd.DataFrame({"Open": [100.0, 101.0], "High": [102.0, 103.0],
                             "Low": [99.0, 100.0], "Close": [101.0, 102.0],
                             "Volume": [1000.0, 1100.0]},
                            index=pd.to_datetime(["2024-01-01", "2024-01-02"]))

    fixture_fetcher = types.ModuleType("app.data.fetcher")
    fixture_fetcher.get_price_df = fake_prices
    monkeypatch.setitem(sys.modules, "app.data.fetcher", fixture_fetcher)
    monkeypatch.setattr(database, "load_prices", lambda ticker, engine, days: fake_prices(ticker))
    monkeypatch.delenv("TR_IDENTITY_FIXTURE_MODE", raising=False)
    params = {"session_date": "2024-01-02", "as_known_at": "2024-01-02T00:00:00Z"}
    try:
        with ops_client(app, tmp_path, monkeypatch) as client:
            chart = client.get("/api/stock/AAA.NS/chart")
            assert chart.status_code == 200
            assert len(chart.json()["candles"]) == 2
            assert {"ma50", "ma150", "ma200", "bb_upper", "bb_lower"}.issubset(chart.json())
            assert client.get("/api/stock/MISSING.NS/chart").status_code == 404
            assert client.get("/api/stock/AAA.NS/chart", params={"days": 29}).status_code == 422

            blocked = client.get("/api/v2/identity/universe", params=params)
            assert blocked.status_code == 503
            assert blocked.json()["detail"]["code"] == "RIGHTS_BLOCKED"
            monkeypatch.setenv("TR_IDENTITY_FIXTURE_MODE", "1")
            large = client.get("/api/v2/identity/universe", params={**params, "fixture_count": 601})
            assert large.status_code == 200
            data = large.json()
            assert data["total"] == 601 and len(data["items"]) == 601
            assert data["rights_mode"] == "SYNTHETIC_ONLY"
            assert data["counts"]["verified"] == 0
            assert client.get("/api/v2/identity/universe", params={
                **params, "fixture_count": 601, "offset": 600, "limit": 1}).json()["items"][0]["legacy_ticker"] == "SYN00600.NS"
            assert client.get("/api/v2/identity/universe", params={
                **params, "as_known_at": "2024-01-02T05:00:00+05:00"}).status_code == 422
    finally:
        engine.dispose()


def test_checked_in_csv_is_fully_accounted_without_official_membership_claim():
    csv_path = Path(__file__).parents[1] / "data" / "nifty500.csv"
    from datetime import timezone
    imported = import_legacy_file(csv_path, source_id="local_csv_unverified",
        universe_id="LOCAL_INPUT_ONLY", effective_session_date=date(2024, 1, 1),
        available_at=datetime(2024, 1, 2, tzinfo=timezone.utc))
    assert imported.counts == {"input": 504, "included": 500, "verified": 0,
                               "provisional": 500, "conflicted": 4, "excluded": 0}
    assert [d.symbol for d in imported.dispositions if d.disposition == "CONFLICTED"] == [
        "DUMMYVEDL1", "DUMMYVEDL2", "DUMMYVEDL3", "DUMMYVEDL4"]


def test_v1_empty_database_response_shapes(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'empty-api-contract.sqlite'}",
                           connect_args={"check_same_thread": False})
    database._ensure_schema(engine)
    monkeypatch.setattr(database, "_engine", engine)
    try:
        with ops_client(app, tmp_path, monkeypatch) as client:
            assert client.get("/health").json() == {"status": "ok"}
            assert client.get("/api/leaderboard").json() == []
            assert client.get("/api/sectors").json() == []
            status = client.get("/api/scan/status")
            assert status.status_code == 200
            assert status.json()["status"] == "no_scan_run"
            assert status.json()["has_data"] is False
            assert client.get("/api/stock/AAA.NS").status_code == 404
    finally:
        engine.dispose()


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
