"""Technical transitions from two comparable, immutable published generations.

The comparison itself is P09's (``analytics.stock_evidence``): same method version, an earlier session, the listing present in both, cohort changes
disclosed. This module only reads that result and decides, per rule condition, whether the condition is TRUE, FALSE or UNKNOWN. UNKNOWN (missing,
stale, method change, membership change, unresolved identity, rights) is never a transition and never a crossing.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.analytics.evidence_contracts import StockEvidenceEnvelope
from app.analytics.stock_evidence import evidence as stock_evidence
from app.monitoring.contracts import FactorStatus, LevelCross, RiskChange, RuleState, ScoreChange
from app.monitoring.store import digest
from app.serving.service import ServingError


@dataclass
class Observation:
    listing_id: str
    issuer_id: str | None
    instrument_id: str | None
    ticker: str | None
    session_date: str
    method_version: str
    published_at: str
    scan_run_id: str
    manifest_sha256: str
    state: str                                   # AVAILABLE | UNAVAILABLE
    reason: str | None = None
    baseline: dict | None = None
    method_changed: bool = False
    cohort_changed: bool = False
    action_between: bool = False
    in_baseline: bool = False
    score_now: float | None = None
    score_before: float | None = None
    rank_now: int | None = None
    rank_before: int | None = None
    rules: dict[str, tuple[str, str]] = field(default_factory=dict)       # criterion_id -> (before, after) where both are known
    factors: dict[str, tuple[str, str]] = field(default_factory=dict)     # factor_id -> (before_state, after_state)
    risk_now: dict[str, float | None] = field(default_factory=dict)
    risk_before: dict[str, float | None] = field(default_factory=dict)
    rule_now: dict[str, str] = field(default_factory=dict)
    evidence_hash: str = ""


@dataclass(frozen=True)
class Truth:
    value: bool | None                           # None = UNKNOWN: not evaluable, never an alert
    reason: str | None = None
    detail: dict = field(default_factory=dict)
    prev: bool | None = None                     # truth at the baseline when it can be derived (level conditions)


def finite(value):
    """Non-finite numbers are missing, never a value that compares False (which would read as a state change)."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def q(value, places=9):
    """Float noise (0.3-0.1) must neither flip a threshold nor split a dedupe key."""
    return None if value is None else round(value, places)


def _risk(data: dict) -> dict[str, float | None]:
    return {m["name"]: (finite(m["value"]) if m["status"] == "AVAILABLE" else None) for m in data["risk"]["metrics"]}


def observe(store, listing_id: str, scan_run_id: str, manifest_sha256: str) -> Observation:
    """One listing against one pinned generation, plus its comparable predecessor. A degraded predecessor yields UNAVAILABLE, never a guess."""
    envelope = StockEvidenceEnvelope.model_validate(stock_evidence(store, listing_id, scan_run_id, manifest_sha256)).model_dump(mode="json")
    data, ident, moves = envelope["data"], envelope["data"]["identity"], envelope["data"]["transitions"]
    obs = Observation(listing_id=listing_id, issuer_id=ident["issuer_id"], instrument_id=ident["instrument_id"], ticker=ident["ticker"],
                      session_date=envelope["as_of_session_date"], method_version=envelope["method_version"], published_at=envelope["published_at"],
                      scan_run_id=scan_run_id, manifest_sha256=manifest_sha256, state="UNAVAILABLE", reason=moves["reason"] or "NO_PRIOR_GENERATION",
                      baseline=moves["baseline"], method_changed=moves["method_changed"], cohort_changed=bool(moves["cohort"].get("cohort_changed")),
                      in_baseline=bool(moves["cohort"].get("listing_in_baseline")))
    obs.score_now = moves["score_change"].get("now") if moves["score_change"].get("now") is not None else data["legacy_score"].get("published_composite")
    obs.score_now = finite(obs.score_now)
    obs.rank_now = moves["rank_change"].get("rank_now")
    obs.action_between = (moves["price_movement"] or {}).get("reason") in ("CORPORATE_ACTION_BETWEEN_GENERATIONS", "RAW_BASIS_CORPORATE_ACTION_IN_WINDOW")
    obs.risk_now = _risk(data)
    obs.rule_now = {c["criterion_id"]: c["status"] for c in data["setup"].get("criteria", []) + data["setup"].get("invalidations", []) if "criterion_id" in c} | \
                   {c["condition_id"]: c["status"] for c in data["setup"].get("invalidations", []) if "condition_id" in c}
    if moves["state"] == "AVAILABLE":
        obs.state, obs.reason = "AVAILABLE", moves["reason"]
        if moves["score_change"]["status"] == "AVAILABLE":
            obs.score_now, obs.score_before = finite(moves["score_change"]["now"]), finite(moves["score_change"]["before"])
        if moves["rank_change"]["status"] == "AVAILABLE":
            obs.rank_now, obs.rank_before = moves["rank_change"]["rank_now"], moves["rank_change"]["rank_before"]
        obs.rules = {t["criterion_id"]: (t["before"], t["after"]) for t in moves["rule_transitions"]}
        obs.factors = {f["factor_id"]: (f["before_state"], f["after_state"]) for f in moves["factor_changes"]}
        if moves["baseline"] and not obs.method_changed and obs.in_baseline:
            try:
                before = StockEvidenceEnvelope.model_validate(stock_evidence(store, listing_id, moves["baseline"]["scan_run_id"], moves["baseline"]["manifest_sha256"])).model_dump(mode="json")
                obs.risk_before = _risk(before["data"])
            except ServingError:
                obs.risk_before = {}
    obs.evidence_hash = digest({"s": obs.session_date, "m": obs.method_version, "sn": obs.score_now, "sb": obs.score_before, "rn": obs.rank_now, "rb": obs.rank_before,
                                "r": sorted(obs.rules.items()), "f": sorted(obs.factors.items()), "rk": sorted(obs.risk_now.items()), "rkb": sorted(obs.risk_before.items()),
                                "st": obs.state, "re": obs.reason, "co": obs.cohort_changed})
    return obs


def _comparable_pair(obs: Observation) -> str | None:
    """Why two generations cannot be compared for THIS listing, or None."""
    if obs.state != "AVAILABLE":
        return obs.reason or "NO_PRIOR_GENERATION"
    if obs.method_changed:
        return "METHOD_CHANGED"
    if not obs.in_baseline:
        return "LISTING_NOT_IN_BASELINE"
    return None


def evaluate(condition, obs: Observation) -> Truth:
    """TRUE / FALSE / UNKNOWN for one technical condition. A missing, stale or incomparable input is UNKNOWN."""
    if obs.issuer_id is None or obs.instrument_id is None:
        return Truth(None, "IDENTITY_UNRESOLVED")                                   # identity is never guessed
    if isinstance(condition, LevelCross):
        now = obs.score_now if condition.metric == "composite_score" else obs.rank_now
        before = obs.score_before if condition.metric == "composite_score" else obs.rank_before
        if now is None:
            return Truth(None, "VALUE_MISSING")
        test = (lambda v: v >= condition.level) if condition.op == "GTE" else (lambda v: v <= condition.level)
        return Truth(test(now), None, {"value": q(now), "level": condition.level}, prev=None if before is None else test(before))
    why = _comparable_pair(obs)
    if why:
        return Truth(None, why)
    if isinstance(condition, ScoreChange):
        if condition.metric == "composite_score":
            if obs.score_now is None or obs.score_before is None:
                return Truth(None, "COMPOSITE_SCORE_MISSING")
            change = q(obs.score_now - obs.score_before)
            if any(state != "VALID" for pair in obs.factors.values() for state in pair):
                return Truth(None, "FACTOR_NOT_VALID", {"change": change})            # a score moved because an input degraded, not because the market did
        else:
            if obs.cohort_changed:
                return Truth(None, "COHORT_CHANGED")                                    # rank positions across different cohorts are not comparable
            if obs.rank_now is None or obs.rank_before is None:
                return Truth(None, "COMPOSITE_RANK_MISSING")
            change = obs.rank_before - obs.rank_now                                     # positive = moved up the ranking
        signed = change
        hit = abs(signed) >= condition.min_abs_change and (condition.direction == "ANY" or (condition.direction == "IMPROVE") == (signed > 0))
        return Truth(hit, None, {"change": q(signed), "metric": condition.metric})
    if isinstance(condition, RuleState):
        pair = obs.rules.get(condition.criterion_id)
        if pair is None:
            now = obs.rule_now.get(condition.criterion_id)
            return Truth(None if now in (None, "UNKNOWN") else False, "RULE_EVIDENCE_UNKNOWN" if now in (None, "UNKNOWN") else None, {"status": now})
        return Truth(pair[1] == condition.to and pair[0] != condition.to, None, {"before": pair[0], "after": pair[1]})
    if isinstance(condition, FactorStatus):
        pair = obs.factors.get(condition.factor_id)
        if pair is None:
            return Truth(False, None, {"state": "UNCHANGED"})
        return Truth(pair[1] == condition.to and pair[0] != condition.to, None, {"before": pair[0], "after": pair[1]})
    if isinstance(condition, RiskChange):
        now, before = obs.risk_now.get(condition.metric), obs.risk_before.get(condition.metric)
        if now is None or before is None:
            return Truth(None, "RISK_METRIC_UNAVAILABLE")
        if before == 0:
            return Truth(None, "ZERO_BASELINE")                                         # a percentage change from zero is undefined, not infinite
        if obs.action_between and condition.metric in ("average_volume_20", "estimated_turnover_20"):
            return Truth(None, "CORPORATE_ACTION_BETWEEN_GENERATIONS")                  # a split or bonus changes share volume by its ratio: not a liquidity change
        pct = q((now / before - 1) * 100)
        hit = abs(pct) >= condition.min_pct and (pct > 0) == (condition.direction == "RISE")
        return Truth(hit, None, {"pct_change": round(pct, 6), "metric": condition.metric})
    return Truth(None, "UNSUPPORTED_CONDITION")
