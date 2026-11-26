"""P12 real API responses from disposable synthetic storage; no providers or production access."""
from dataclasses import replace
from datetime import timedelta
import json
from pathlib import Path
import socket
import sys
import pytest

from app.analytics.stock_evidence import comparison, evidence
from app.scans import generations
from app.serving.query import Query
from app.serving.service import leaderboard
from tests.test_research_p12 import api
from tests.test_serving_p05 import fixture_store
from tests.p09_fixture import publish
from tests.p10_fixture import ISIN_B, raw
from tests.p11_fixture import rights11, stmt

root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=True)
mp = pytest.MonkeyPatch()
def blocked(*args, **kwargs):
    raise AssertionError("P12 browser fixtures cannot open network connections")
mp.setattr(socket, "create_connection", blocked)
mp.setattr(socket.socket, "connect", blocked)
mp.setattr(generations, "_now", lambda: "2026-11-01T12:00:00+00:00")
stores = fixture_store.__wrapped__(root, mp)
store = next(stores)
try:
    env = api.__wrapped__(root, mp, store)
    env.ingest_and_normalize("synthetic_financial_reports", [stmt("quarter", [("Revenue from operations", "31", "28")])])
    env.ingest_and_normalize("synthetic_financial_reports", [stmt("standalone", [("Revenue from operations", "19", "17")], basis="STANDALONE")])
    env.ingest_and_normalize("synthetic_financial_reports", [stmt("beta", [("Net interest income", "40", "30")], refs=(("ISIN", ISIN_B),),
        periods="c1=2025-04-01..2026-03-31 ANNUAL; c2=2024-04-01..2025-03-31 ANNUAL", period_end="2026-03-31", period_type="ANNUAL")])
    dividend = "The Board of Directors recommended a dividend of Rs. 5.50 per equity share for the financial year ended 31 March 2026."
    env.ingest_and_normalize("synthetic_filings", [replace(raw("dividend", body=dividend.encode(), mime="text/plain"), event_date_raw="2026-10-30")])
    def identity(value):
        value["identity"] = {listing: {"issuer_id": issuer, "instrument_id": f"ins_{issuer}"} for listing, issuer in
            (("NSE:AAA", "iss_a"), ("NSE:BBB", "iss_a"), ("NSE:CCC", "iss_b"))}
    pin = publish(store, "p12-browser", listings=("NSE:AAA", "NSE:BBB", "NSE:CCC"), p09_transform=identity)
    def research(listing="NSE:AAA", issuer="iss_a", **kwargs):
        response = env.client.get(f"/api/v2/issuers/{issuer}/research", params={"listing_id": listing,
            "scan_run_id": pin.scan_run_id, "manifest_sha256": pin.manifest_digest, **kwargs})
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        return response.json()
    out = {"leaderboard": leaderboard(store, Query(), limit=1000),
        "evidence": {listing: evidence(store, listing, pin.scan_run_id, pin.manifest_digest) for listing in ("NSE:AAA", "NSE:BBB", "NSE:CCC")},
        "compare_shared": comparison(store, ["NSE:AAA", "NSE:BBB"], pin.scan_run_id, pin.manifest_digest, 126),
        "compare_distinct": comparison(store, ["NSE:AAA", "NSE:CCC"], pin.scan_run_id, pin.manifest_digest, 126),
        "research": {listing: research(listing, issuer) for listing, issuer in (("NSE:AAA", "iss_a"), ("NSE:BBB", "iss_a"), ("NSE:CCC", "iss_b"))},
        "standalone": research(consolidation="STANDALONE")}
    env.clock.advance(days=2, hours=2)
    env.ingest_and_normalize("synthetic_filings", [replace(raw("late", body=dividend.replace("5.50", "7.00").encode(), mime="text/plain", published="2026-11-02T18:00:00+05:30"), event_date_raw="2026-11-02")])
    out["later_cutoff"] = "2026-11-02T15:00:00.000Z"
    out["later"] = research(as_known_at=out["later_cutoff"])
    env.set_rights(rights11(drop_derived=True))
    out["revoked"] = research()
    (root / "p12.json").write_text(json.dumps(out))
    print(json.dumps({"listings": 3, "facts": len(out["research"]["NSE:AAA"]["facts"]), "events": len(out["later"]["events"])}))
finally:
    try:
        next(stores)
    except StopIteration:
        pass
    mp.undo()
