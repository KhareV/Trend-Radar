"""Scan member accounting: every configured security ends in one terminal disposition; a missing output is never counted as scanned."""
import pandas as pd
import pytest
from sqlalchemy import create_engine

from app.data.universe import StockInfo
from app.database import get_scan_members, metadata, record_scan_members
from app.scans import accounting as A
from app.scanner import _scan_single


def info(name, isin, ticker="X.NS"):
    return StockInfo(ticker, name, "S", "I", isin)


def test_the_four_placeholder_rows_and_a_real_security_without_closes_are_classified_differently():
    # the real configured rows (backend/data/nifty500.csv)
    assert A.classify_member("Dummy Vedanta Ltd. 1", "DU1205A01025", 0, 263)[0] == A.EXCLUDED_PLACEHOLDER
    assert A.classify_member("Dummy Vedanta Ltd. 4", "DU4205A01025", 0, 263)[0] == A.EXCLUDED_PLACEHOLDER
    d, reason = A.classify_member("J.B. Chemicals & Pharmaceuticals Ltd.", "INE572A01036", 0, 263)
    assert d == A.INVALID_PRICE_DATA and "263 price rows" in reason, "a real ISIN is never a placeholder just because its prices are missing"


def test_placeholder_needs_both_a_dummy_name_and_an_invalid_isin():
    assert not A.is_placeholder("Dummy Corp", "INE572A01036")           # valid ISIN: not a placeholder
    assert not A.is_placeholder("Real Corp", "DU1205A01025")            # real-looking name: not a placeholder
    assert not A.is_placeholder("Real Corp", "")


def test_unscorable_reasons_are_distinct_and_the_threshold_is_the_original_22():
    assert A.classify_member("N", "INE000A01010", 0, 0)[0] == A.SOURCE_UNAVAILABLE
    assert A.classify_member("N", "INE000A01010", 0, 5)[0] == A.INVALID_PRICE_DATA
    assert A.classify_member("N", "INE000A01010", 21, 21)[0] == A.INSUFFICIENT_HISTORY
    assert A.classify_member("N", "INE000A01010", 22, 22) is None


def test_reconciliation_adds_up_and_refuses_a_missing_or_unknown_member():
    universe = ["A", "B", "C", "D"]
    ok = {"A": (A.SCORED, ""), "B": (A.SCORED, ""), "C": (A.EXCLUDED_PLACEHOLDER, "x"), "D": (A.INVALID_PRICE_DATA, "y")}
    s = A.reconcile(universe, ok)
    assert s["universe"] == 4 and s["scored"] == 2 and s["excluded"] == 1 and s["unavailable"] == 1 and s["failed"] == 0
    with pytest.raises(A.AccountingError):
        A.reconcile(universe, {k: v for k, v in ok.items() if k != "D"})           # a member silently missing
    with pytest.raises(A.AccountingError):
        A.reconcile(universe, {**ok, "E": (A.SCORED, "")})                         # a member that is not configured
    with pytest.raises(A.AccountingError):
        A.reconcile(universe, {**ok, "D": ("DONE", "")})                           # an unknown disposition
    with pytest.raises(A.AccountingError):
        A.reconcile(["A", "A"], {"A": (A.SCORED, "")})                             # duplicated configuration


def test_the_scanner_no_longer_returns_nothing_for_an_unscorable_security():
    """The original returned None and the caller still counted the security as scanned."""
    empty = pd.DataFrame({"Close": [float("nan")] * 30})
    out = _scan_single("J.NS", empty, pd.DataFrame(), 50.0, None, 50.0, info("J.B. Chemicals", "INE572A01036", "J.NS"), None, None)
    assert out[0] == A.INVALID_PRICE_DATA
    out = _scan_single("D.NS", empty, pd.DataFrame(), 50.0, None, 50.0, info("Dummy Vedanta Ltd. 1", "DU1205A01025", "D.NS"), None, None)
    assert out[0] == A.EXCLUDED_PLACEHOLDER
    out = _scan_single("N.NS", pd.DataFrame(), pd.DataFrame(), 50.0, None, 50.0, info("N", "INE000A01010", "N.NS"), None, None)
    assert out[0] == A.SOURCE_UNAVAILABLE


def test_dispositions_persist_per_scan_and_round_trip(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 's.sqlite'}")
    metadata.create_all(engine)
    members = {"A.NS": (A.SCORED, "scored"), "B.NS": (A.INVALID_PRICE_DATA, "no closes")}
    record_scan_members(engine, "2026-11-10", 1, members)
    record_scan_members(engine, "2026-11-10", 1, members)                  # idempotent
    from sqlalchemy import text
    with engine.begin() as c:
        c.execute(text("INSERT INTO scan_log (id, status) VALUES (1, 'completed')"))
    assert get_scan_members(engine) == members
