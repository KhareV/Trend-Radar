"""Scan orchestration: P01 membership + the v1 scoring kernel's output + the scan's member accounting -> ONE atomic, verified P03 generation.

This is the integration step the v2.1 plan called for in P03 (`scans/orchestrator`) and that was never built, so the original scanner and the v2 generation architecture ran side by side.
It does not score anything and it does not read a provider: it receives what the frozen legacy_v1 kernel already produced (the v1 leaderboard row, per-stock record and chart payload for each
scored security) and publishes it with full accounting. If anything fails, the run is marked FAILED and the previously active generation stays active."""
from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from typing import Any, Mapping

from app.data.membership import import_legacy_csv
from app.scans import accounting as A
from sqlalchemy import select

from app.quant.methods import verify_legacy_source
from app.scans.generations import TERMINAL, GenerationStore, runs
from app.scans.sessions import phantom_dates
from app.serving.query import DETAIL_SCHEMA

FACTOR_FIELDS = {"rs_rank": "rs_score", "momentum_12_1": "momentum_12_1_score", "trend_template": "trend_template_score", "vcp": "vcp_score", "mansfield_stage2": "mansfield_score",
                 "high_proximity": "high_proximity_score", "frog_in_pan": "frog_in_pan_score", "risk_adjusted_momentum": "risk_adj_score", "volume_surge": "volume_score", "adx": "adx_score"}
# scan disposition -> P03 member disposition. Data that cannot be scored is an INELIGIBLE member with the scan's own reason code (a documented outcome); only a real scoring exception is
# QUARANTINED, which the P03 policy refuses to publish.
TO_GENERATION = {A.SCORED: "VALID", A.INSUFFICIENT_HISTORY: "INELIGIBLE", A.INVALID_PRICE_DATA: "INELIGIBLE", A.SOURCE_UNAVAILABLE: "INELIGIBLE", A.NOT_ELIGIBLE: "EXCLUDED_BY_POLICY",
                 A.EXCLUDED_PLACEHOLDER: "EXCLUDED_BY_POLICY", A.FAILED: "QUARANTINED"}


STALE_DAYS = 7                  # a scored security whose last real bar is older than this many days before the session is recorded as stale in the accounting
MIN_CLOSES_FOR = {"momentum_12_1": 253, "trend_template": 200}      # lookback each factor needs; fewer closes than this make the factor value a placeholder, not a measurement


class OrchestrationError(RuntimeError):
    pass


@dataclass(frozen=True)
class ScanBundle:
    """What the frozen kernel produced for ONE scored security (v1 shapes, exactly as the original exporter wrote them)."""
    ticker: str                    # the v1 ticker, e.g. "HFCL.NS"
    row: dict                      # the v1 leaderboard row
    stock: dict                    # the v1 per-stock record (about 70 fields)
    chart: dict | None             # the v1 chart payload (candles, MAs, Bollinger bands)


@dataclass(frozen=True)
class PublishResult:
    scan_run_id: str
    manifest_sha256: str
    session_date: str
    counts: dict
    universe: dict


def sanitize(value: Any) -> Any:
    """NaN/inf cannot be stored as JSON numbers; they were 'no value' in v1 and stay None (missing), never zero."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, dict):
        return {k: sanitize(v) for k, v in value.items()}
    return value


def latest_session(bundles: Mapping[str, ScanBundle]) -> str:
    """The latest trading SESSION that actually has a price bar (a holiday or weekend has none), as opposed to the day the scan ran."""
    phantom = phantom_dates(b.chart["candles"] for b in bundles.values() if b.chart and b.chart.get("candles"))      # holiday bars the provider filled in are not sessions
    last = Counter(next((c["time"] for c in reversed(b.chart["candles"]) if c["time"] not in phantom), None) for b in bundles.values() if b.chart and b.chart.get("candles"))
    last.pop(None, None)
    if not last:
        raise OrchestrationError("no price bars in any scored security")
    return last.most_common(1)[0][0]


def publish_scan(store: GenerationStore, *, csv_text: str, bundles: Mapping[str, ScanBundle], scan_members: Mapping[str, tuple[str, str]] | None, scan_date: date,
                 scan_completed_at: datetime, source_label: str, source_id: str = "owner_nifty500_csv", owner: str = "scan-orchestrator", min_scored_fraction: float = 0.95) -> PublishResult:
    verify_legacy_source()                                      # the scores must come from the pinned legacy_v1 formulas; a changed formula must not publish under this method id
    session = latest_session(bundles)
    universe = import_legacy_csv(csv_text, source_id=source_id, universe_id="NIFTY500_LOCAL_CSV", effective_session_date=date.fromisoformat(session), available_at=scan_completed_at)
    by_ticker = {m.legacy_ticker: m for m in universe.memberships if m.legacy_ticker}
    isin_of = {d.listing_id: d.source_isin for d in universe.dispositions if d.listing_id}
    stray = sorted(set(bundles) - set(by_ticker))
    if stray:
        raise OrchestrationError(f"scored securities that P01 did not accept as members: {stray[:5]}")

    plan: dict[str, tuple[str, str]] = {}                       # v1 ticker -> (scan disposition, reason)
    for ticker in by_ticker:
        if ticker in bundles:
            if scan_members and scan_members.get(ticker, (A.SCORED, ""))[0] != A.SCORED:
                raise OrchestrationError(f"{ticker} has a score but the scan recorded {scan_members[ticker][0]}")
            plan[ticker] = (A.SCORED, "scored")
        elif scan_members and ticker in scan_members:
            disp, reason = scan_members[ticker]
            plan[ticker] = (A.SOURCE_UNAVAILABLE, "the scan recorded a score but its payload could not be built") if disp == A.SCORED else (disp, reason)
        else:
            plan[ticker] = (A.SOURCE_UNAVAILABLE, "no score and no scan accounting for this member")
    scored = sum(1 for d, _ in plan.values() if d == A.SCORED)
    if scored / max(1, len(plan)) < min_scored_fraction:
        raise OrchestrationError(f"only {scored} of {len(plan)} members scored (< {min_scored_fraction:.0%}); the active generation is kept")

    phantom = phantom_dates(b.chart["candles"] for b in bundles.values() if b.chart and b.chart.get("candles"))
    stale = {}
    for ticker, b in bundles.items():
        if b.chart and b.chart.get("candles"):
            last = next((c["time"] for c in reversed(b.chart["candles"]) if c["time"] not in phantom), None)
            if last and (date.fromisoformat(session) - date.fromisoformat(last)).days > STALE_DAYS:
                stale[ticker] = last
    excluded_rows = [{"row": d.row_number, "symbol": d.symbol, "disposition": d.disposition, "reason": d.reason, "isin": d.source_isin, "name": d.source_name}
                     for d in universe.dispositions if d.listing_id is None]
    accounting = {"universe_input": universe.counts["input"], "members": len(by_ticker), "excluded_rows": excluded_rows,
                  "scan_dispositions": dict(Counter(d for d, _ in plan.values())),
                  "not_scored": {t: {"disposition": d, "reason": r} for t, (d, r) in sorted(plan.items()) if d != A.SCORED},
                  "stale_last_bar": dict(sorted(stale.items())), "holiday_dates_ignored": sorted(phantom)}
    artifact = json.dumps(accounting, sort_keys=True, indent=1).encode()
    digest = sha256()
    for part in (artifact, scan_completed_at.isoformat().encode(), source_label.encode()):
        digest.update(part)
    for ticker in sorted(bundles):                              # the key covers everything that was published, so the same scan is recognised and a changed one is a new attempt
        digest.update(json.dumps([ticker, sanitize(bundles[ticker].row), sanitize(bundles[ticker].stock), sanitize(bundles[ticker].chart)], sort_keys=True, separators=(",", ":")).encode())
    base_key = f"scan-{scan_date.isoformat()}-{digest.hexdigest()[:24]}"
    vintages = {"source_label": source_label[:120], "scan_completed_at": scan_completed_at.isoformat(), "scan_date": scan_date.isoformat(), "universe_input": str(universe.counts["input"]),
                "universe_included": str(len(by_ticker)), "universe_excluded": str(len(excluded_rows)), "legacy_source_verified": "true"}

    listing_of = {t: m.listing_id for t, m in by_ticker.items()}
    done = _existing(store, base_key)
    if isinstance(done, PublishResult):
        return PublishResult(done.scan_run_id, done.manifest_sha256, session, {**accounting["scan_dispositions"], "members": len(by_ticker)}, {"input": universe.counts["input"], "excluded": len(excluded_rows)})
    key, parent = done
    run = store.create_run(idempotency_key=key, owner_id=owner, universe_revision_id=universe.revision.revision_id, session_date=date.fromisoformat(session),
                           expected_listings=tuple(sorted(listing_of.values())), provider_vintages=vintages, method_version="legacy_v1", parent_run_id=parent)
    try:
        store.transition(run, owner, "INGESTING")
        store.transition(run, owner, "CALCULATING")
        for ticker, (disp, reason) in plan.items():
            listing = listing_of[ticker]
            store.record_member(run, owner, listing, TO_GENERATION[disp], disp)
            if disp == A.SCORED:
                stock = bundles[ticker].stock
                closes = len((bundles[ticker].chart or {}).get("candles") or [])
                for factor, field in FACTOR_FIELDS.items():
                    numeric = isinstance(stock.get(field), (int, float)) and not isinstance(stock.get(field), bool)
                    state = "MISSING" if not numeric else "INSUFFICIENT" if closes < MIN_CLOSES_FOR.get(factor, 0) else "VALID"       # a placeholder from too little history is not a measurement
                    store.record_factor(run, owner, listing, factor, state)
        store.transition(run, owner, "STAGING")
        for ticker, b in bundles.items():
            listing, row, stock = listing_of[ticker], b.row, b.stock
            store.stage_payload(run, owner, listing, {
                "listing_id": listing, "ticker": ticker.removesuffix(".NS"), "legacy_ticker": ticker, "isin": isin_of.get(listing), "name": row.get("name"), "sector": row.get("sector"),
                "composite_score": row.get("composite_score"), "last_price": row.get("last_price"), "rs_rank": row.get("rs_rank"),
                "trend_template_pass": None if row.get("trend_template_pass") is None else bool(row["trend_template_pass"]),
                "vcp_detected": None if row.get("vcp_detected") is None else bool(row["vcp_detected"]), "chart": None, "rights_mode": store.rights_mode,
                "legacy_v1": {"schema": DETAIL_SCHEMA, "row": sanitize(row), "stock": sanitize(stock), "chart": sanitize(b.chart)}})
        store.stage_artifact(run, owner, "universe_accounting.json", artifact)
        store.validate(run, owner)
        pin = store.publish(run, owner, expected_pointer_version=store.pin().pointer_version)
    except Exception as exc:
        try:
            store.transition(run, owner, "FAILED", reason=f"{type(exc).__name__}: {str(exc)[:120]}")
        except Exception as inner:                              # noqa: BLE001 - report both: a run left non-terminal is recovered by the next publish
            raise OrchestrationError(f"publication failed ({type(exc).__name__}: {str(exc)[:120]}) and the run could not be marked FAILED ({type(inner).__name__}); the active generation is unchanged") from exc
        raise OrchestrationError(f"publication failed; the previously active generation is unchanged: {type(exc).__name__}: {str(exc)[:160]}") from exc
    return PublishResult(pin.scan_run_id, pin.manifest_digest, session, {**accounting["scan_dispositions"], "members": len(by_ticker)}, {"input": universe.counts["input"], "excluded": len(excluded_rows)})


def _existing(store: GenerationStore, base_key: str):
    """Idempotency. The identical scan already published -> its result (a no-op). A previous attempt that failed or was interrupted -> a NEW attempt (key suffix, parent = the failed run)."""
    attempt, parent = 0, None
    while True:
        key = base_key if attempt == 0 else f"{base_key}-r{attempt}"
        with store.engine.connect() as conn:
            row = conn.execute(select(runs.c.scan_run_id, runs.c.state).where(runs.c.intent_key == key)).first()
        if row is None:
            return key, parent
        if row.state == "PUBLISHED":
            receipt = store.publication_receipt(row.scan_run_id)
            return PublishResult(row.scan_run_id, receipt["manifest_digest"], "", {}, {})
        if row.state not in TERMINAL:
            store.recover_interrupted()                          # a single publisher per workspace: an earlier attempt that never finished is failed, not resumed
        parent, attempt = row.scan_run_id, attempt + 1
