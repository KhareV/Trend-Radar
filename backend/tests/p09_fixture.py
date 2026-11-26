"""Disposable synthetic P09 generations published through the real P03 store (no providers)."""
from __future__ import annotations

from datetime import date, timedelta
from hashlib import sha256
import json
import math

from app.quant.methods import CANDIDATE_COVERAGE_V1, CANDIDATE_MIN_LOOKBACK, FACTOR_IDS
from app.quant.types import FactorEvidence, FactorState

OWNER = "p09-fixture"
SESSIONS = [day for day in (date(2024, 1, 1) + timedelta(days=i) for i in range(640)) if day.weekday() < 5]
AT = 300                                   # default as-of index: 301 pinned sessions of history
DIGEST = sha256(b"p09-fixture").hexdigest()


def returns(kind: str, count: int, phase: int = 0) -> list[float]:
    if kind == "trend":
        return [0.0008 + 0.006 * math.sin((i + phase) * 0.9) for i in range(count)]
    if kind == "bench":
        return [0.0005 + 0.004 * math.sin((i + phase) * 0.9 + 0.3) for i in range(count)]
    if kind == "alt":
        return [0.01 if i % 2 == 0 else -0.01 for i in range(count)]
    if kind == "constant":
        return [0.0] * count
    if kind == "up":
        return [0.002] * count
    raise ValueError(kind)


def closes_from(kind: str, count: int, phase: int = 0, base: float = 100.0) -> list[float]:
    value, out = base, [base]
    for r in returns(kind, count - 1, phase):
        value *= 1 + r
        out.append(value)
    return out


def bars_for(closes: list[float], *, gap_every: int = 10, zero_volume_at: set[int] = frozenset(), at: int = AT) -> list[dict]:
    bars = []
    for index, close in enumerate(closes[: at + 1]):
        previous = closes[index - 1] if index else close
        opened = previous * (1.025 if gap_every and index and index % gap_every == 0 else 1.001)
        bars.append({"session_date": SESSIONS[index].isoformat(), "open": opened,
                     "high": max(opened, close) * 1.002, "low": min(opened, close) * 0.998, "close": close,
                     "volume": 0 if index in zero_volume_at else 1000 + (index % 7) * 10})
    return bars


def candidate_rows(run: str, listing: str, *, invalid=False, missing=("vcp", "adx")) -> list[dict]:
    rows = []
    for number, factor in enumerate(FACTOR_IDS):
        if factor in missing:
            rows.append(FactorEvidence(scan_run_id=run, listing_id=listing, method_id=CANDIDATE_COVERAGE_V1.method_id,
                                       factor_id=factor, state=FactorState.MISSING_INPUT, reason="fixture input absent").as_dict())
            continue
        rows.append(FactorEvidence(
            scan_run_id=run, listing_id=listing, method_id=CANDIDATE_COVERAGE_V1.method_id, factor_id=factor,
            state=FactorState.VALID, score=40.0 + number * 5, raw_value=0.1 * number, normalized_value=0.5,
            lookback_sessions=CANDIDATE_MIN_LOOKBACK[factor], input_digest=DIGEST,
            available_at=__import__("datetime").datetime(2026, 1, 1, tzinfo=__import__("datetime").timezone.utc),
            price_basis="RECONSTRUCTED_AS_KNOWN", source_vintage="fixture-vintage-1", cohort_digest=DIGEST).as_dict())
    if invalid:
        rows[0]["available_at"] = "2999-01-01T00:00:00+00:00"          # future-known evidence must be rejected
    return rows


def legacy_scores(number: int, fallback=("vcp",)) -> dict:
    """Factor rows consistent with the headline flags the payload publishes (see publish): the frozen legacy code
    gives trend_template 100 only when all 8 criteria pass, VCP 0 when not detected, and RS (rank - 1) / 98 x 100."""
    rows = {factor: {"score": float((number * 7 + index * 11) % 100), "state": "VALID", "raw_value": 0.01 * index, "raw_unit": "fraction"}
            for index, factor in enumerate(FACTOR_IDS)}
    rows["trend_template"]["score"] = 100.0 if number % 2 == 0 else 62.5
    rows["rs_rank"]["score"] = (60 + number - 1) / 98 * 100
    for factor in fallback:                      # a missing input: the legacy composite consumed a neutral 50
        rows[factor].update(score=50.0, state="MISSING")
    return rows


def publish(store, name, *, at=AT, listings=("NSE:AAA", "NSE:BBB"), kinds=None, expected=None, basis="RECONSTRUCTED_AS_KNOWN",
            known_through="auto", actions=None, benchmark="NIFTY_500", bench_missing=(), p09=True, calendar=True,
            chart_transform=None, p09_transform=None, scores=None, candidate=True, classification="classification-v1",
            sectors=None, session_offset=0, universe=None, bench_kind="bench", last_prices=None,
            candidate_missing=("vcp", "adx"), bench_transform=None, method_version="legacy_v1"):
    kinds = kinds or {}
    expected = list(expected if expected is not None else listings)
    session = SESSIONS[at]
    run = store.create_run(idempotency_key=name, owner_id=OWNER, universe_revision_id=universe or name, session_date=session,
                           expected_listings=tuple(expected), provider_vintages={"fixture": "p09"}, method_version=method_version)
    store.transition(run, OWNER, "INGESTING")
    store.transition(run, OWNER, "CALCULATING")
    for key in expected:
        store.record_member(run, OWNER, key, "VALID" if key in listings else "INELIGIBLE", "FIXTURE")
        if key in listings:
            store.record_factor(run, OWNER, key, "momentum", "VALID")
    store.transition(run, OWNER, "STAGING")
    legacy, cand = {}, {}
    for number, key in enumerate(listings):
        closes = closes_from(kinds.get(key, "trend"), at + 1, phase=number * 3)
        bars = bars_for(closes, at=at)
        if chart_transform:
            bars = chart_transform(key, bars)
        legacy[key] = legacy_scores(number)
        score = (scores or {}).get(key, "legacy")
        if score == "legacy":
            from app.quant.methods import legacy_reproduce
            score = legacy_reproduce({factor: legacy[key][factor]["score"] for factor in FACTOR_IDS}).composite_score
        cand[key] = candidate_rows(run, key, missing=candidate_missing) if candidate else []
        store.stage_payload(run, OWNER, key, {
            "listing_id": key, "ticker": key.split(":")[1], "name": f"Synthetic {key}",
            "sector": (sectors or {}).get(key, "Synthetic raw sector"), "composite_score": score, "rs_rank": 60 + number,
            "last_price": (last_prices or {}).get(key, bars[-1]["close"] if bars else None), "trend_template_pass": number % 2 == 0,
            "vcp_detected": False, "rights_mode": "SYNTHETIC_ONLY", "chart": bars})
    if calendar:
        value = {"schema_version": "P07_EVIDENCE_V1", "rights_mode": "SYNTHETIC_ONLY", "market": "NSE", "currency": "INR",
                 "calendar_version": "fixture-calendar-v1", "sessions": [day.isoformat() for day in SESSIONS[: at + 1]],
                 "classification_version": classification,
                 "classifications": {key: {"sector_id": (sectors or {}).get(key, "TECH"), "name": (sectors or {}).get(key, "Technology")}
                                     for key in listings}}
        store.stage_artifact(run, OWNER, "p07/evidence.json", json.dumps(value).encode())
    if p09:
        through = session.isoformat() if known_through == "auto" else known_through
        value = {"schema_version": "P09_EVIDENCE_V1", "rights_mode": "SYNTHETIC_ONLY", "chart_price_basis": basis,
                 "adjustment_vintage": "fixture-adjust-1", "volume_unit": "SHARES",
                 "corporate_actions_known_through": through, "corporate_actions": actions or {},
                 "legacy": legacy, "candidate": cand,
                 "identity": {listings[0]: {"issuer_id": "ISS-1", "instrument_id": "INS-1"}} if listings else {}}
        if p09_transform:
            p09_transform(value)
        store.stage_artifact(run, OWNER, "p09/evidence.json", json.dumps(value).encode())
    if benchmark:
        closes = closes_from(bench_kind, at + 1, base=1000.0)
        value = {"schema_version": "P09_BENCHMARK_SERIES_V1", "rights_mode": "SYNTHETIC_ONLY", "listing_or_index_id": benchmark,
                 "source": "SYNTHETIC_FIXTURE", "market": "NSE", "currency": "INR",
                 "bars": [{"session_date": SESSIONS[i].isoformat(), "close": closes[i]} for i in range(at + 1)
                          if SESSIONS[i].isoformat() not in bench_missing]}
        if bench_transform:
            bench_transform(value)
        store.stage_artifact(run, OWNER, "p09/benchmark.json", json.dumps(value).encode())
    store.stage_artifact(run, OWNER, "fixture.json", b"{}")
    store.validate(run, OWNER)
    return store.publish(run, OWNER, expected_pointer_version=store.pin().pointer_version)
