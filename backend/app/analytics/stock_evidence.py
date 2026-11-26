"""P09 stock evidence, risk, transitions and 2-5 listing comparison over one pinned generation.

Everything is derived from a single P03/P05-verified generation (plus, for
transitions only, one explicitly identified earlier generation). Artifacts
``p09/evidence.json`` and ``p09/benchmark.json`` are manifest-hashed exactly
like P07's, read through the same verified loader, and never trusted beyond
their typed schema. Rights, integrity and pinning reuse ``verified()``; there is
no second rights evaluator, factor vocabulary or cache.
"""
from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
from hashlib import sha256
import json
from math import isfinite

from pydantic import ValidationError
from sqlalchemy import select

from app.analytics.breadth import window as bar_window
from app.analytics import stock_risk as risk
from app.analytics.evidence_contracts import BenchmarkSeries, Evidence
from app.analytics.service import artifact, expected_ids, load, prior_pin
from app.analytics.sectors import classification
from app.quant.attribution import attribute_scores
from app.quant.eligibility import EligibilityPolicy
from app.quant.methods import (CANDIDATE_COVERAGE_V1, FACTOR_IDS, LEGACY_V1, legacy_reproduce,
                               verify_legacy_source)
from app.quant.types import FactorEvidence, FactorState
from app.scans.generations import GenerationPin, artifacts, manifests, payloads, runs
from app.screening.evaluator import derived
from app.serving.service import ServingError, envelope, verified

EVIDENCE_VERSION = "P09_V1"
PRICE_SERIES_SESSIONS = 252
RS_ROUNDING_TOLERANCE = 0.011
# The frozen scanner computes the composite from sub-scores that are already rounded inside their signal modules (rs and momentum are rounded to two
# decimals AFTER the composite is formed) and rounds the composite once. Recomputing from the stored rows can therefore differ from the published value by one
# 0.01 tick (simulated over 300,000 vectors: max 0.0100); the bound below is the conservative worst case 3 x 0.005 and ASSUMES exported sub-scores keep at least
# two decimals (a one-decimal exporter would break it). The previous 0.005 reported about 7% of consistent real-scanner rows as MISMATCH.
COMPOSITE_ROUNDING_TOLERANCE = 0.0151
COMPARE_WINDOWS = (63, 126, 252)
LABELS = {
    "rs_rank": "Relative strength rank", "momentum_12_1": "12-1 momentum", "trend_template": "Trend template",
    "vcp": "Volatility contraction pattern", "mansfield_stage2": "Mansfield stage 2", "high_proximity": "52-week high proximity",
    "frog_in_pan": "Frog-in-the-pan path smoothness", "risk_adjusted_momentum": "Risk-adjusted momentum",
    "volume_surge": "Volume surge / pocket pivot", "adx": "ADX trend strength",
}
CONTEXT_TABS = [
    {"tab_id": "financials", "label": "Financial statements and ratios", "state": "NOT_CONNECTED", "available_after": "P12"},
    {"tab_id": "events", "label": "Corporate events and disclosures", "state": "NOT_CONNECTED", "available_after": "P11"},
    {"tab_id": "monitoring", "label": "Watchlists, catalysts and alerts", "state": "NOT_CONNECTED", "available_after": "P14"},
    {"tab_id": "assistant", "label": "Research assistant", "state": "NOT_CONNECTED", "available_after": "P19"},
]
WARNINGS = ["SYNTHETIC_FIXTURE_ONLY", "DESCRIPTIVE_NOT_PREDICTIVE", "NOT_INVESTMENT_ADVICE"]


@lru_cache(maxsize=1)
def _legacy_source_verified() -> bool:
    verify_legacy_source()
    return True


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


# ---- artifacts ------------------------------------------------------------------------------
def load_evidence(store, pin, manifest, listing_ids=None):
    raw = artifact(store, pin, manifest, "p09/evidence.json")
    if raw is None:
        return None
    try:
        value = Evidence.model_validate(raw)
    except ValidationError as exc:
        raise ServingError("INVALID_P09_EVIDENCE", 503) from exc
    session = date.fromisoformat(manifest["session_date"])
    if value.corporate_actions_known_through is not None and value.corporate_actions_known_through > session:
        raise ServingError("INVALID_P09_EVIDENCE", 503)          # actions cannot be known through a future date
    if listing_ids is not None:
        for group in (value.legacy, value.candidate, value.identity, value.corporate_actions):
            if not set(group) <= listing_ids:
                raise ServingError("INVALID_P09_EVIDENCE", 503)  # evidence for a listing that is not in this generation
    return value


def load_benchmark(store, pin, manifest, session: date):
    raw = artifact(store, pin, manifest, "p09/benchmark.json")
    info = {"state": "UNAVAILABLE", "listing_or_index_id": None, "label": "No pinned benchmark series",
            "basis": "UNAVAILABLE", "reason": "NO_PINNED_BENCHMARK_SERIES"}
    if raw is None:
        return None, info
    try:
        series = BenchmarkSeries.model_validate(raw)
    except ValidationError as exc:
        raise ServingError("INVALID_P09_BENCHMARK", 503) from exc
    if any(bar.session_date > session for bar in series.bars):
        raise ServingError("FUTURE_BENCHMARK_EVIDENCE", 503)
    if risk.unexplained_gap([bar.close for bar in series.bars]):
        raise ServingError("BENCHMARK_IMPOSSIBLE_GAP", 503)       # an index does not move more than 5x between adjacent sessions
    proxy = series.listing_or_index_id == "^NSEI"
    info = {"state": "AVAILABLE", "listing_or_index_id": series.listing_or_index_id,
            "label": "Nifty 50 index proxy — synthetic fixture" if proxy else "Nifty 500 index — synthetic fixture",
            "basis": "INDEX_PROXY" if proxy else "EXACT_INDEX", "reason": None}
    return {bar.session_date.isoformat(): bar.close for bar in series.bars}, info


def recheck(store, pin):
    """Final release gate for one pin: rights, publication state and manifest/artifact/payload index, without re-parsing.

    ``load()`` already hashed every payload and artifact for this request and the response is built only from those
    verified bytes. What can still change before release is rights metadata, publication state or the stored index, so
    those are re-read: the manifest digest, every artifact's (path, sha256, size, rights class) against the manifest,
    and the payload (listing, sha256) index against the manifest. Byte-level tampering that happens after ``load()``
    cannot enter this response; it is caught by the next request's full verification.
    """
    with store.engine.connect() as conn:
        artifact_rows = conn.execute(select(artifacts.c.path, artifacts.c.sha256, artifacts.c.size, artifacts.c.rights_class)
                                     .where(artifacts.c.scan_run_id == pin.scan_run_id).order_by(artifacts.c.path)).all()
        payload_rows = conn.execute(select(payloads.c.listing_id, payloads.c.sha256).where(payloads.c.scan_run_id == pin.scan_run_id)
                                    .order_by(payloads.c.listing_id)).all()
        state = conn.execute(select(runs.c.state).where(runs.c.scan_run_id == pin.scan_run_id)).scalar_one_or_none()
        record = conn.execute(select(manifests.c.payload_json, manifests.c.sha256).where(manifests.c.scan_run_id == pin.scan_run_id)).first()
    if any(row.rights_class != "SYNTHETIC_ONLY" for row in artifact_rows):
        raise ServingError("RIGHTS_BLOCKED", 403)
    if state != "PUBLISHED" or record is None or record.sha256 != pin.manifest_digest or sha256(record.payload_json.encode()).hexdigest() != record.sha256:
        raise ServingError("GENERATION_INTEGRITY_FAILED", 503)
    try:
        manifest = json.loads(record.payload_json)
        expected_artifacts = [(entry["path"], entry["sha256"], entry["size"], entry["rights_class"]) for entry in manifest["artifacts"]]
        expected_payloads = [(entry["listing_id"], entry["sha256"]) for entry in manifest["payloads"]]
    except (ValueError, KeyError, TypeError) as exc:
        raise ServingError("GENERATION_INTEGRITY_FAILED", 503) from exc
    if (not artifact_rows or [tuple(row) for row in artifact_rows] != sorted(expected_artifacts)
            or [tuple(row) for row in payload_rows] != sorted(expected_payloads)):
        raise ServingError("GENERATION_INTEGRITY_FAILED", 503)


def _entry(manifest, path):
    entry = next((entry for entry in manifest["artifacts"] if entry["path"] == path), None)
    return entry["sha256"] if entry else None


# ---- guarded price windows --------------------------------------------------------------------
class Prices:
    """Per-listing access to complete, basis-checked windows of the pinned chart."""

    def __init__(self, item, calendar, session: date, p09: Evidence | None):
        self.item, self.calendar, self.session, self.p09 = item, calendar, session, p09

    def basis_problem(self, first: str | None, last: str | None) -> str | None:
        if self.p09 is None:
            return "PRICE_BASIS_UNDECLARED"
        if self.p09.chart_price_basis != "RAW":
            return None
        known = self.p09.corporate_actions_known_through
        if known is None or known < self.session:
            return "RAW_BASIS_ACTIONS_UNDECLARED"
        actions = self.p09.corporate_actions.get(self.item["listing_id"], [])
        if first and last and any(first <= action.ex_date.isoformat() <= last for action in actions):
            return "RAW_BASIS_CORPORATE_ACTION_IN_WINDOW"
        return None

    def stale(self) -> str | None:
        chart = self.item.get("chart") or []
        if not chart:
            return "NO_CHART_BARS"
        return None if chart[-1]["session_date"] == self.session.isoformat() else "CHART_ENDS_BEFORE_AS_OF_SESSION"

    def action_in(self, first: str, last: str) -> bool:
        if self.p09 is None:
            return False
        return any(first <= action.ex_date.isoformat() <= last for action in self.p09.corporate_actions.get(self.item["listing_id"], []))

    def bars(self, size: int, fields: tuple[str, ...]):
        """Complete window of ``size`` pinned sessions, or (None, reason). Never bridges a gap."""
        late = self.stale()
        if late:
            return None, late
        bars, reason = bar_window(self.item, self.calendar, self.session, size, fields)
        if bars is None:
            return None, reason
        problem = self.basis_problem(bars[0]["session_date"], bars[-1]["session_date"])
        if problem:
            return None, problem
        # Volume units are only declared as shares: a declared split/bonus inside a volume window is not assumed to be adjusted.
        if "volume" in fields and self.action_in(bars[0]["session_date"], bars[-1]["session_date"]):
            return None, "CORPORATE_ACTION_IN_VOLUME_WINDOW"
        if "close" in fields and risk.unexplained_gap([bar["close"] for bar in bars]):
            return None, "IMPOSSIBLE_GAP_OR_ACTION_UNVERIFIED"
        return bars, None


def _fail(name_unit_pairs, window, reason, method="see P09_RISK_V1"):
    return [risk.metric(name, None, unit, window, 0, method, reason=reason) for name, unit in name_unit_pairs]


def _named(metrics, suffix):
    for item in metrics:
        item["name"] = f"{item['name']}_{suffix}"
    return metrics


def risk_metrics(prices: Prices, benchmark_closes, benchmark_id) -> list[dict]:
    """All P09_RISK_V1 metrics for one listing; unavailable ones carry an explicit reason."""
    out: list[dict] = []
    # realized volatility (63 and 252 returns)
    for size in (63, 252):
        bars, reason = prices.bars(size + 1, ("close",))
        if bars is None:
            out.append(risk.metric(f"volatility_{size}", None, "fraction (annualized)", f"{size} returns", 0,
                                   f"sample std of {size} adjacent simple returns x sqrt(252)", reason=reason))
        else:
            m = risk.realized_volatility([bar["close"] for bar in bars], size, f"volatility_{size}")
            out.append(m)
    # drawdown / recovery (252 sessions)
    bars, reason = prices.bars(252, ("close",))
    if bars is None:
        out.extend(_named(_fail([("max_drawdown", "fraction"), ("current_drawdown", "fraction"), ("drawdown_recovery", "sessions")],
                                "252 sessions", reason), "252"))
        stock_returns = None
    else:
        out.extend(_named(risk.drawdown_profile([bar["close"] for bar in bars], [bar["session_date"] for bar in bars], 252), "252"))
    # beta / correlation on explicitly aligned sessions (252 returns)
    bars, reason = prices.bars(253, ("close",))
    if bars is None:
        out.extend(_named(_fail([("beta", "ratio"), ("correlation", "ratio")], "252 returns", reason), "252"))
    elif benchmark_closes is None:
        out.extend(_named(risk.beta_correlation([], [], 252, None), "252"))
    else:
        stock, bench, last_pair = [], [], None
        for index in range(1, len(bars)):
            previous, current = bars[index - 1]["session_date"], bars[index]["session_date"]
            stock.append(bars[index]["close"] / bars[index - 1]["close"] - 1)
            b0, b1 = benchmark_closes.get(previous), benchmark_closes.get(current)
            bench.append(b1 / b0 - 1 if b0 and b1 else None)
            if bench[-1] is not None:
                last_pair = current
        out.extend(_named(risk.beta_correlation(stock, bench, 252, benchmark_id, last_pair_date=last_pair), "252"))
    # opening gaps (126 sessions)
    bars, reason = prices.bars(127, ("open", "close"))
    if bars is None:
        out.extend(_named(_fail([("gap_frequency", "fraction of sessions"), ("largest_up_gap", "fraction"), ("largest_down_gap", "fraction")],
                                "126 gaps", reason), "126"))
    else:
        out.extend(_named(risk.gap_profile([bar["open"] for bar in bars[1:]], [bar["close"] for bar in bars[:-1]], 126), "126"))
    # liquidity (20 sessions)
    bars, reason = prices.bars(20, ("close", "volume"))
    if bars is None:
        out.extend(_named(_fail([("average_volume", "shares/session"), ("zero_volume_sessions", "sessions"),
                                 ("estimated_turnover", "INR/observed session")], "20 sessions", reason), "20"))
    else:
        raw = prices.p09 is not None and prices.p09.chart_price_basis == "RAW"
        out.extend(_named(risk.liquidity_profile([bar["close"] for bar in bars], [bar["volume"] for bar in bars], raw), "20"))
    # distance from moving averages
    for size in (50, 200):
        bars, reason = prices.bars(size, ("close",))
        if bars is None:
            out.append(risk.metric(f"ma{size}_distance", None, "fraction", f"{size} sessions", 0,
                                   f"last close / simple average of the last {size} closes - 1", reason=reason))
        else:
            out.append(risk.average_distance([bar["close"] for bar in bars], size, f"ma{size}_distance"))
    return out


# ---- setup rules ------------------------------------------------------------------------------
def setup_rules(prices: Prices, contradictions: frozenset[str] = frozenset()) -> dict:
    item = prices.item

    def flag(name, check):
        value = item.get(name)
        # A headline flag that contradicts its own exported factor score is not evidence either way.
        if check in contradictions:
            return "UNKNOWN"
        return "UNKNOWN" if value is None else ("MET" if value else "NOT_MET")

    def versus_average(size):
        bars, reason = prices.bars(size, ("close",))
        if bars is None:
            return "UNKNOWN", f"unavailable: {reason}"
        average = 0.0
        for bar in bars:
            average += bar["close"] / size
        close = bars[-1]["close"]
        position = "EQUAL" if abs(close - average) <= 1e-12 * abs(average) else ("ABOVE" if close > average else "BELOW")
        return position, f"last close {close:.4g} vs {size}-session average {average:.4g}"

    above50, why50 = versus_average(50)
    above200, why200 = versus_average(200)
    tt, vcp = flag("trend_template_pass", "trend_template"), flag("vcp_detected", "vcp")
    return {"rule_version": "P09_SETUP_V1", "criteria": [
        {"criterion_id": "trend_template", "label": "Trend template criteria passed (frozen legacy_v1 rule)", "status": tt,
         "evidence": "trend_template_pass from the pinned generation" if tt != "UNKNOWN" else ("HEADLINE_FACTOR_CONTRADICTION: the flag disagrees with its exported factor score" if "trend_template" in contradictions else "no trend template evidence")},
        {"criterion_id": "vcp", "label": "Volatility contraction pattern detected (frozen legacy_v1 rule)", "status": vcp,
         "evidence": "vcp_detected from the pinned generation" if vcp != "UNKNOWN" else ("HEADLINE_FACTOR_CONTRADICTION: the flag disagrees with its exported factor score" if "vcp" in contradictions else "no VCP evidence")},
        {"criterion_id": "above_ma50", "label": "Last close above its 50-session simple average",
         "status": {"ABOVE": "MET", "EQUAL": "NOT_MET", "BELOW": "NOT_MET"}.get(above50, "UNKNOWN"), "evidence": why50},
        {"criterion_id": "above_ma200", "label": "Last close above its 200-session simple average",
         "status": {"ABOVE": "MET", "EQUAL": "NOT_MET", "BELOW": "NOT_MET"}.get(above200, "UNKNOWN"), "evidence": why200}],
        "invalidations": [
            {"condition_id": "trend_template_fails", "label": "Invalidated if the trend template no longer passes",
             "status": {"MET": "NOT_TRIGGERED", "NOT_MET": "TRIGGERED"}.get(tt, "UNKNOWN"), "evidence": "trend_template_pass" if tt != "UNKNOWN" else "no usable trend template evidence"},
            {"condition_id": "close_below_ma50", "label": "Invalidated if the close is below its 50-session average",
             "status": {"ABOVE": "NOT_TRIGGERED", "EQUAL": "NOT_TRIGGERED", "BELOW": "TRIGGERED"}.get(above50, "UNKNOWN"), "evidence": why50},
            {"condition_id": "close_below_ma200", "label": "Invalidated if the close is below its 200-session average",
             "status": {"ABOVE": "NOT_TRIGGERED", "EQUAL": "NOT_TRIGGERED", "BELOW": "TRIGGERED"}.get(above200, "UNKNOWN"), "evidence": why200}],
        "disclaimer": "Descriptive rule states for review only. They are not a forecast, price target, stop-loss, position size or recommendation."}


# ---- score decomposition ----------------------------------------------------------------------
def _legacy(item, p09: Evidence | None):
    weights = {key: LEGACY_V1.factor_weights[key] for key in FACTOR_IDS}
    weights_sha = sha256(json.dumps(weights, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    entries = p09.legacy.get(item["listing_id"]) if p09 else None
    lines = {}
    base = {"method_id": "legacy_v1", "published_composite": item.get("composite_score"), "weights_sha256": weights_sha,
            "neutral_fallback_weight": 0.0, "headline_contradictions": []}
    if not entries or set(entries) != set(FACTOR_IDS):
        reason = "LEGACY_FACTORS_NOT_EXPORTED" if not entries else "LEGACY_FACTORS_INCOMPLETE"
        for factor in FACTOR_IDS:
            lines[factor] = {"state": "ABSENT", "score": None, "stand_in_score": None, "raw_value": None, "raw_unit": None,
                             "contribution": None, "counted_as": "NOT_COUNTED"}
        return {**base, "status": "UNAVAILABLE", "reason": reason, "recomputed_total": None, "contribution_sum": None,
                "residual": None, "reproduces_published": None}, lines, weights
    _legacy_source_verified()
    scores = {factor: entries[factor].score for factor in FACTOR_IDS}
    total = legacy_reproduce(scores).composite_score
    fallback = 0.0
    contributions = {}
    for factor in FACTOR_IDS:
        entry = entries[factor]
        observed = entry.state == "VALID"
        contributions[factor] = round(weights[factor] * entry.score, 4)
        if not observed:
            fallback += weights[factor]
        # Only a VALID factor has an observed score; for any other state the number the frozen composite
        # consumed is a neutral stand-in and is reported as such, never as the factor's score.
        lines[factor] = {"state": entry.state, "score": entry.score if observed else None,
                         "stand_in_score": None if observed else entry.score, "raw_value": entry.raw_value, "raw_unit": entry.raw_unit,
                         "contribution": contributions[factor], "counted_as": "OBSERVED" if observed else "NEUTRAL_FALLBACK"}
    published = item.get("composite_score")
    contribution_sum = round(sum(contributions.values()), 4)
    reproduces = None if published is None else abs(published - total) <= COMPOSITE_ROUNDING_TOLERANCE
    # Headline flags the P05 payload publishes must agree with the exported factor rows (relationships fixed by
    # the frozen legacy code: 8 criteria x 12.5 points; VCP score 0 when not detected; RS score = (rank - 1) / 98 x 100).
    contradictions = []
    def valid(factor):
        return entries[factor].state == "VALID"
    flag = item.get("trend_template_pass")
    if flag is not None and valid("trend_template") and (entries["trend_template"].score == 100.0) != flag:
        contradictions.append("trend_template")
    flag = item.get("vcp_detected")
    if flag is not None and valid("vcp") and (entries["vcp"].score > 0) != flag:
        contradictions.append("vcp")
    rank = item.get("rs_rank")
    # The frozen scanner stores rank and score each rounded to two decimals: a rank error of 0.005 maps to 0.0052 points
    # and the score's own rounding adds 0.005, so a consistent row can differ by up to 0.0102. 0.011 flags only real disagreement.
    if _is_number(rank) and valid("rs_rank") and abs(entries["rs_rank"].score - min(max((rank - 1) / 98 * 100, 0.0), 100.0)) > RS_ROUNDING_TOLERANCE:
        contradictions.append("rs_rank")
    status, reason = "AVAILABLE", None
    if published is None:
        status, reason = "MISMATCH", "COMPOSITE_SCORE_MISSING"      # nothing was compared: never report a recomputed number as an available, reconciled score
    elif reproduces is False:
        status, reason = "MISMATCH", "PUBLISHED_COMPOSITE_NOT_REPRODUCED"
    elif contradictions:
        status, reason = "MISMATCH", "HEADLINE_FACTOR_CONTRADICTION"
    return {**base, "status": status, "reason": reason, "recomputed_total": total, "contribution_sum": contribution_sum,
            "residual": round(total - contribution_sum, 4), "reproduces_published": reproduces,
            "neutral_fallback_weight": round(fallback, 10), "headline_contradictions": contradictions}, lines, weights


def _candidate(item, p09: Evidence | None, scan_run_id: str, published: str):
    empty_line = {"state": "ABSENT", "score": None, "raw_value": None, "normalized_value": None, "effective_weight": None,
                  "contribution": None, "lookback_sessions": None, "price_basis": None, "source_vintage": None,
                  "available_at": None, "input_digest": None, "cohort_digest": None, "reason": None}
    lines = {factor: dict(empty_line) for factor in FACTOR_IDS}
    base = {"method_id": CANDIDATE_COVERAGE_V1.method_id, "policy_id": None, "policy_hash": None, "eligible": None,
            "eligible_weight": None, "total_score": None, "unrounded_total": None, "rounding_residual": None,
            "missing_factors": list(FACTOR_IDS), "quality_reasons": [], "cohort_digest": None, "evidence_digest": None,
            "as_known_at": None, "published": False}
    raw = p09.candidate.get(item["listing_id"]) if p09 else None
    if not raw:
        return {**base, "status": "UNAVAILABLE", "reason": "CANDIDATE_EVIDENCE_NOT_EXPORTED"}, lines, "ABSENT"
    try:
        evidence = []
        for entry in raw:
            data = entry.model_dump()
            data["state"] = FactorState(data["state"])
            if data.get("available_at"):
                data["available_at"] = datetime.fromisoformat(data["available_at"])
            item_evidence = FactorEvidence(**data)
            if item_evidence.scan_run_id != scan_run_id or item_evidence.listing_id != item["listing_id"]:
                raise ValueError("candidate evidence belongs to another run or listing")
            evidence.append(item_evidence)
        as_known = datetime.fromisoformat(published.replace("Z", "+00:00"))
        attribution = attribute_scores(tuple(evidence), CANDIDATE_COVERAGE_V1, EligibilityPolicy(), as_known_at=as_known)
    except (ValueError, TypeError, KeyError, ArithmeticError, ValidationError):
        # Any rejection (including numeric overflow or malformed decimals) degrades only the shadow panel.
        return {**base, "status": "INVALID_EVIDENCE", "reason": "CANDIDATE_EVIDENCE_REJECTED"}, lines, "INVALID"
    for entry in evidence:
        # Below the eligibility threshold the renormalized weights are not a score and must not read like one.
        weight = attribution.effective_weights.get(entry.factor_id) if attribution.eligible else None
        lines[entry.factor_id] = {
            "state": entry.state.value, "score": entry.score, "raw_value": entry.raw_value,
            "normalized_value": entry.normalized_value, "effective_weight": weight,
            "contribution": attribution.contributions.get(entry.factor_id) if attribution.eligible else None, "lookback_sessions": entry.lookback_sessions,
            "price_basis": entry.price_basis, "source_vintage": entry.source_vintage,
            "available_at": entry.available_at.isoformat() if entry.available_at else None,
            "input_digest": entry.input_digest, "cohort_digest": entry.cohort_digest, "reason": entry.reason}
    return {**base, "status": "SHADOW_DISABLED", "reason": None, "policy_id": attribution.policy_id,
            "policy_hash": attribution.policy_hash, "eligible": attribution.eligible,
            "eligible_weight": attribution.eligible_weight, "total_score": attribution.total_score,
            "unrounded_total": attribution.unrounded_total, "rounding_residual": attribution.rounding_residual,
            "missing_factors": list(attribution.missing_factors), "quality_reasons": list(attribution.quality_reasons),
            "cohort_digest": attribution.cohort_digest, "evidence_digest": attribution.evidence_digest,
            "as_known_at": attribution.as_known_at}, lines, "PRESENT"


# ---- transitions ------------------------------------------------------------------------------
def _close_on(item, day: str):
    bar = next((bar for bar in (item.get("chart") or []) if bar["session_date"] == day), None)
    value = bar.get("close") if bar else None
    return value if _is_number(value) and value > 0 else None


def _baseline_pin(store, manifest):
    """Latest earlier-session generation of the same method that was ALSO published no later than the current one."""
    with store.engine.connect() as conn:
        current = conn.execute(select(runs.c.finished_at).where(runs.c.scan_run_id == manifest["scan_run_id"])).scalar_one()
        row = conn.execute(select(runs.c.scan_run_id, manifests.c.sha256).join(manifests, manifests.c.scan_run_id == runs.c.scan_run_id).where(
            runs.c.state == "PUBLISHED", runs.c.session_date < date.fromisoformat(manifest["session_date"]),
            runs.c.method_version == manifest["method_version"], runs.c.finished_at <= current).order_by(
            runs.c.session_date.desc(), runs.c.finished_at.desc(), runs.c.scan_run_id).limit(1)).first()
    return GenerationPin(0, row[0], row[1]) if row else None


def transitions(store, pin, manifest, items, item, p09, prices_now, compare_pin):
    """Transitions never fail the current evidence because the baseline is unusable: they degrade explicitly."""
    try:
        return _transitions(store, pin, manifest, items, item, p09, prices_now, compare_pin)
    except _BaselineFault as fault:
        return _degraded(fault.reason)


class _BaselineFault(Exception):
    """A fault attributable to the comparison generation only; current-generation faults are never converted into this."""
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _degraded(reason):
    return {"state": "UNAVAILABLE", "reason": reason, "baseline": None, "comparable": False, "method_changed": False, "cohort": {},
            "price_movement": {}, "rank_change": {}, "score_change": {}, "factor_changes": [], "rule_transitions": [],
            "factor_comparison": {"status": "UNAVAILABLE", "reason": reason}, "rule_comparison": {"status": "UNAVAILABLE", "reason": reason},
            "notes": ["The comparison generation could not be used (rights or integrity); nothing from it is shown."]}


def _transitions(store, pin, manifest, items, item, p09, prices_now, compare_pin):
    notes = ["Price movement, factor change and membership change are reported separately; none is a forecast."]
    base = {"state": "UNAVAILABLE", "reason": None, "baseline": None, "comparable": False, "method_changed": False,
            "cohort": {}, "price_movement": {}, "rank_change": {}, "score_change": {}, "factor_changes": [],
            "rule_transitions": [], "factor_comparison": {"status": "UNAVAILABLE", "reason": "NO_PRIOR_GENERATION"},
            "rule_comparison": {"status": "UNAVAILABLE", "reason": "NO_PRIOR_GENERATION"}, "notes": notes}
    baseline_pin = compare_pin or _baseline_pin(store, manifest)
    if baseline_pin is None:
        return {**base, "reason": "NO_PRIOR_GENERATION"}
    if baseline_pin.scan_run_id == pin.scan_run_id:
        raise ServingError("COMPARISON_REQUIRES_EARLIER_SESSION")
    try:
        old, old_items, _, old_calendar = load(store, baseline_pin)
    except ServingError as exc:
        if exc.status in (403, 503):
            raise _BaselineFault("BASELINE_RIGHTS_BLOCKED" if exc.status == 403 else "BASELINE_UNAVAILABLE") from exc
        raise
    if old["session_date"] >= manifest["session_date"]:
        raise ServingError("COMPARISON_REQUIRES_EARLIER_SESSION")
    now_expected = expected_ids(store, manifest)               # a fault here belongs to the CURRENT generation and propagates
    try:
        old_p09 = load_evidence(store, baseline_pin, old, {row['listing_id'] for row in old_items})
        old_expected = expected_ids(store, old)
    except ServingError as exc:
        if exc.status in (403, 503):
            raise _BaselineFault("BASELINE_RIGHTS_BLOCKED" if exc.status == 403 else "BASELINE_UNAVAILABLE") from exc
        raise
    old_by_id = {row["listing_id"]: row for row in old_items}
    method_changed = old["method_version"] != manifest["method_version"]
    cohort = {"current_expected": len(now_expected), "baseline_expected": len(old_expected),
              "added": len(now_expected - old_expected), "removed": len(old_expected - now_expected),
              "current_eligible": len(items), "baseline_eligible": len(old_items),
              "listing_in_baseline": item["listing_id"] in old_by_id,
              "cohort_changed": now_expected != old_expected or len(items) != len(old_items)}
    result = {**base, "state": "AVAILABLE", "baseline": {"scan_run_id": baseline_pin.scan_run_id, "manifest_sha256": baseline_pin.manifest_digest,
              "session_date": old["session_date"], "method_version": old["method_version"]},
              "method_changed": method_changed, "cohort": cohort}
    if cohort["cohort_changed"]:
        notes.append("The eligible cohort differs between the two generations; rank positions are shown with cohort sizes and a percentile.")
    if method_changed:
        notes.append("METHOD_CHANGED: scores, ranks and factor changes are not compared across method versions.")
        result["reason"] = "METHOD_CHANGED"
    previous = old_by_id.get(item["listing_id"])
    not_compared = "METHOD_CHANGED" if method_changed else ("LISTING_NOT_IN_BASELINE" if previous is None else None)
    factor_comparison = {"status": "UNAVAILABLE", "reason": not_compared or "EVIDENCE_NOT_EXPORTED"}
    rule_comparison = {"status": "UNAVAILABLE", "reason": not_compared or "EVIDENCE_NOT_EXPORTED"}
    # price movement: each close comes from its own generation; never stitched.
    movement = {"status": "UNAVAILABLE", "reason": None, "current_close": None, "baseline_close": None, "change_fraction": None, "basis_match": None}
    if previous is None:
        movement["reason"] = "LISTING_NOT_IN_BASELINE"
    else:
        same_basis = (p09 is not None and old_p09 is not None and p09.chart_price_basis == old_p09.chart_price_basis
                      and p09.adjustment_vintage == old_p09.adjustment_vintage)
        movement["basis_match"] = same_basis
        now_close, then_close = _close_on(item, manifest["session_date"]), _close_on(previous, old["session_date"])
        declared = (p09.corporate_actions.get(item["listing_id"], []) if p09 else []) + (old_p09.corporate_actions.get(item["listing_id"], []) if old_p09 else [])
        action_between = any(old["session_date"] < action.ex_date.isoformat() <= manifest["session_date"] for action in declared)
        raw = bool(p09 and p09.chart_price_basis == "RAW")
        if raw:
            known = p09.corporate_actions_known_through
            if known is None or known < date.fromisoformat(manifest["session_date"]):
                movement["reason"] = "RAW_BASIS_ACTIONS_UNDECLARED"
        if movement["reason"] is None:
            if not same_basis:
                movement["reason"] = "PRICE_BASIS_OR_VINTAGE_MISMATCH"
            elif action_between:
                # The same adjustment-vintage label cannot be true across a declared split or bonus.
                movement["reason"] = "RAW_BASIS_CORPORATE_ACTION_IN_WINDOW" if raw else "CORPORATE_ACTION_BETWEEN_GENERATIONS"
            elif now_close is None or then_close is None:
                movement["reason"] = "CLOSE_NOT_OBSERVED"
            else:
                movement.update(status="AVAILABLE", current_close=now_close, baseline_close=then_close,
                                change_fraction=now_close / then_close - 1)
    result["price_movement"] = movement
    # rank, score, factors, rules: only for the same method version.
    rank = {"status": "UNAVAILABLE", "reason": "METHOD_CHANGED" if method_changed else None}
    score = {"status": "UNAVAILABLE", "reason": rank["reason"], "now": item.get("composite_score"), "before": None, "change": None}
    if not method_changed:
        if previous is None:
            rank["reason"] = score["reason"] = "LISTING_NOT_IN_BASELINE"
        else:
            def position(rows, session, target):
                records = derived(rows, session, "UNIVERSE")
                scored = [r for r in records if r["values"]["composite_rank"] is not None]
                mine = next((r for r in records if r["item"]["listing_id"] == target), None)
                return (mine["values"]["composite_rank"] if mine else None), len(scored)
            rank_now, size_now = position(items, manifest["session_date"], item["listing_id"])
            rank_then, size_then = position(old_items, old["session_date"], item["listing_id"])
            if rank_now is None or rank_then is None:
                rank["reason"] = "COMPOSITE_SCORE_MISSING"
            else:
                rank = {"status": "AVAILABLE", "reason": None, "rank_now": rank_now, "rank_before": rank_then,
                        "improvement": rank_then - rank_now, "cohort_size_now": size_now, "cohort_size_before": size_then,
                        "top_share_now": rank_now / size_now, "top_share_before": rank_then / size_then,
                        "top_share_change": rank_now / size_now - rank_then / size_then,
                        "rank_basis": "COMPETITION_RANK_ELIGIBLE_SCORED_PAYLOAD"}
            a, b = item.get("composite_score"), previous.get("composite_score")
            if a is not None and b is not None:
                score = {"status": "AVAILABLE", "reason": None, "now": a, "before": b, "change": a - b}
            else:
                score["reason"] = "COMPOSITE_SCORE_MISSING"
        # factor changes (frozen legacy_v1 sub-scores), jointly present only
        if previous is not None and p09 and old_p09:
            now_legacy, then_legacy = p09.legacy.get(item["listing_id"]), old_p09.legacy.get(item["listing_id"])
            if now_legacy and then_legacy:
                if set(now_legacy) == set(then_legacy) == set(FACTOR_IDS):
                    factor_comparison = {"status": "AVAILABLE", "reason": None}
                    for factor in FACTOR_IDS:
                        a, b = now_legacy[factor], then_legacy[factor]
                        if (a.state, a.score) == (b.state, b.score):
                            continue
                        observed = a.state == "VALID" and b.state == "VALID"
                        result["factor_changes"].append({"factor_id": factor, "before_state": b.state, "after_state": a.state,
                            "before_score": b.score if b.state == "VALID" else None, "after_score": a.score if a.state == "VALID" else None,
                            "change": a.score - b.score if observed else None})
                else:
                    # A factor row missing on either side was never compared, so an empty list must not read as "no change".
                    factor_comparison = {"status": "UNAVAILABLE", "reason": "LEGACY_FACTORS_INCOMPLETE"}
        if previous is not None:
            old_prices = Prices(previous, old_calendar, date.fromisoformat(old["session_date"]), old_p09)
            before = setup_rules(old_prices, frozenset(_legacy(previous, old_p09)[0]["headline_contradictions"]))
            after = setup_rules(prices_now, frozenset(_legacy(item, p09)[0]["headline_contradictions"]))
            compared, skipped = [], []
            for group, key in (("criteria", "criterion_id"), ("invalidations", "condition_id")):
                for left, right in zip(before[group], after[group]):
                    # UNKNOWN -> known is missing evidence arriving, not a declared rule deteriorating; it is also not "unchanged".
                    if "UNKNOWN" in (left["status"], right["status"]):
                        skipped.append(right[key])
                        continue
                    compared.append(right[key])
                    if left["status"] != right["status"]:
                        result["rule_transitions"].append({"criterion_id": right[key], "before": left["status"], "after": right["status"]})
            rule_comparison = {"status": "AVAILABLE" if not skipped else ("PARTIAL" if compared else "UNAVAILABLE"),
                               "reason": None if not skipped else ("RULE_EVIDENCE_UNKNOWN_FOR_SOME" if compared else "RULE_EVIDENCE_UNKNOWN"),
                               "compared_ids": compared, "skipped_ids": skipped}
    result["rank_change"], result["score_change"] = rank, score
    result["factor_comparison"], result["rule_comparison"] = factor_comparison, rule_comparison
    result["comparable"] = not method_changed and previous is not None and not cohort["cohort_changed"]
    return result


# ---- stock evidence ---------------------------------------------------------------------------
def _classification(item, calendar):
    entry = classification(item, calendar)
    return (entry.sector_id, entry.name) if entry else (None, None)


def evidence(store, listing_id, scan_run_id, manifest_sha256, compare_run_id=None, compare_manifest_sha256=None):
    if not scan_run_id or not manifest_sha256:
        raise ServingError("PIN_REQUIRED")
    if bool(compare_run_id) != bool(compare_manifest_sha256):
        raise ServingError("COMPARISON_PIN_REQUIRED")
    if not listing_id or len(listing_id) > 128:
        raise ServingError("INVALID_LISTING_ID")
    pin = GenerationPin(0, scan_run_id, manifest_sha256)
    manifest, items, published, calendar = load(store, pin)
    item = next((row for row in items if row["listing_id"] == listing_id), None)
    if item is None:
        raise ServingError("LISTING_NOT_FOUND", 404)
    session = date.fromisoformat(manifest["session_date"])
    p09 = load_evidence(store, pin, manifest, {row["listing_id"] for row in items})
    series, benchmark_info = load_benchmark(store, pin, manifest, session)
    prices = Prices(item, calendar, session, p09)
    legacy_total, legacy_lines, weights = _legacy(item, p09)
    candidate_total, candidate_lines, candidate_state = _candidate(item, p09, scan_run_id, published)
    factors = [{"factor_id": factor, "label": LABELS[factor], "legacy_weight": weights[factor],
                "legacy": legacy_lines[factor], "candidate": candidate_lines[factor]} for factor in FACTOR_IDS]
    metrics = risk_metrics(prices, series, benchmark_info["listing_or_index_id"])
    available = sum(1 for metric in metrics if metric["status"] == "AVAILABLE")
    sector_id, sector_name = _classification(item, calendar)
    exposure = {"state": "UNAVAILABLE", "reason": "NO_PINNED_CLASSIFICATION", "raw_sector_label": item.get("sector")}
    if sector_id is not None:
        members = sum(1 for row in items if _classification(row, calendar)[0] == sector_id)
        exposure = {"state": "AVAILABLE", "reason": None, "sector_id": sector_id, "sector_name": sector_name,
                    "sector_listing_count": members, "eligible_listing_count": len(items),
                    "listing_count_share": members / len(items),
                    "note": "Share of eligible listings in the pinned classification, not a portfolio or market-cap weight."}
    caveats = ["Descriptive, backward-looking statistics; they say nothing about future risk or return.",
               "Synthetic fixture data. Volume is exchange-reported shares and turnover is not a capacity or tradability statement.",
               "A metric needs every pinned session in its window; a missing session makes it unavailable instead of being bridged."]
    if p09 is None:
        caveats.append("PRICE_BASIS_UNDECLARED: this generation has no P09 evidence artifact, so price-based metrics are withheld.")
    bars = (item.get("chart") or [])[-PRICE_SERIES_SESSIONS:]
    late = prices.stale()
    last_close = bars[-1].get("close") if bars else None
    last_price = item.get("last_price")
    matches = None if not (_is_number(last_close) and _is_number(last_price)) else abs(last_price - last_close) <= 1e-9 * max(1.0, abs(last_close))
    price_series = {"state": "UNAVAILABLE" if not bars else ("STALE" if late else "AVAILABLE"), "reason": late,
                    "as_of_session_date": manifest["session_date"], "last_bar_date": bars[-1]["session_date"] if bars else None,
                    "last_price_matches_chart_close": matches,
                    "price_basis": p09.chart_price_basis if p09 else None, "adjustment_vintage": p09.adjustment_vintage if p09 else None,
                    "price_unit": "INR/share", "volume_unit": "shares", "calendar_version": calendar.calendar_version if calendar else None,
                    "bars": [{"session_date": bar["session_date"], "open": bar.get("open"), "high": bar.get("high"),
                              "low": bar.get("low"), "close": bar.get("close"), "volume": bar.get("volume")} for bar in bars]}
    ident = p09.identity.get(listing_id) if p09 else None
    linked = bool(ident and ident.issuer_id and ident.instrument_id)
    compare_pin = GenerationPin(0, compare_run_id, compare_manifest_sha256) if compare_run_id else None
    moves = transitions(store, pin, manifest, items, item, p09, prices, compare_pin)
    refs = [{"kind": "scan_generation", "ref": scan_run_id, "sha256": manifest_sha256}]
    for path in ("p09/evidence.json", "p09/benchmark.json", "p07/evidence.json"):
        digest = _entry(manifest, path)
        if digest:
            refs.append({"kind": "artifact", "ref": path, "sha256": digest})
    warnings = list(WARNINGS)
    if late:
        warnings.append(late)
    if matches is False:
        warnings.append("LAST_PRICE_DISAGREES_WITH_CHART_CLOSE")
    if legacy_total["status"] == "MISMATCH":
        warnings.append(legacy_total["reason"])
    messages = []
    if p09 is None:
        messages.append("This generation has no P09 evidence artifact; only the P05 headline fields, chart and legacy score are shown.")
    data = {"evidence_version": EVIDENCE_VERSION,
            "identity": {"listing_id": listing_id, "ticker": item["ticker"], "name": item.get("name"), "raw_sector_label": item.get("sector"),
                         "sector_id": sector_id, "sector_name": sector_name,
                         "classification_version": calendar.classification_version if calendar else None,
                         "issuer_id": ident.issuer_id if linked else None, "instrument_id": ident.instrument_id if linked else None,
                         "identity_state": "FIXTURE_LINK" if linked else "UNRESOLVED"},
            "evidence_state": {"artifact": "PRESENT" if p09 else "NOT_EXPORTED_FOR_GENERATION",
                               "listing_legacy_factors": "ABSENT" if legacy_total["status"] == "UNAVAILABLE" else "PRESENT",
                               "listing_candidate_factors": candidate_state, "messages": messages},
            "price_basis": p09.chart_price_basis if p09 else None, "legacy_score": legacy_total, "candidate_score": candidate_total,
            "factors": factors, "price_series": price_series,
            "risk": {"method_version": risk.METHOD_VERSION,
                     "status": "AVAILABLE" if available == len(metrics) else ("PARTIAL" if available else "UNAVAILABLE"),
                     "price_basis": p09.chart_price_basis if p09 else None, "benchmark": benchmark_info, "metrics": metrics,
                     "sector_exposure": exposure, "caveats": caveats},
            "setup": setup_rules(prices, frozenset(legacy_total["headline_contradictions"])), "transitions": moves, "context_tabs": CONTEXT_TABS,
            "source_refs": refs, "warnings": warnings}
    # Final release gate for everything this response was built from. A baseline whose rights or integrity changed
    # while the response was assembled removes the derived transitions; the current generation fails closed.
    if moves.get("baseline") is not None:
        try:
            recheck(store, GenerationPin(0, moves["baseline"]["scan_run_id"], moves["baseline"]["manifest_sha256"]))
        except ServingError as exc:
            if exc.status not in (403, 503):
                raise
            data["transitions"] = _degraded("BASELINE_RIGHTS_BLOCKED" if exc.status == 403 else "BASELINE_UNAVAILABLE")
    recheck(store, pin)
    return envelope(pin, manifest, published, data)


# ---- comparison -------------------------------------------------------------------------------
def comparison(store, listing_ids, scan_run_id, manifest_sha256, sessions=126):
    if not scan_run_id or not manifest_sha256:
        raise ServingError("PIN_REQUIRED")
    if not 2 <= len(listing_ids) <= 5 or len(set(listing_ids)) != len(listing_ids) or any(not x or len(x) > 128 for x in listing_ids):
        raise ServingError("INVALID_COMPARE_LISTINGS")
    if sessions not in COMPARE_WINDOWS:
        raise ServingError("INVALID_COMPARE_WINDOW")
    pin = GenerationPin(0, scan_run_id, manifest_sha256)
    manifest, items, published, calendar = load(store, pin)
    session = date.fromisoformat(manifest["session_date"])
    by_id = {row["listing_id"]: row for row in items}
    present = [by_id[x] for x in listing_ids if x in by_id]
    missing = [{"listing_id": x, "reason": "NOT_IN_PINNED_GENERATION"} for x in listing_ids if x not in by_id]
    p09 = load_evidence(store, pin, manifest, {row["listing_id"] for row in items})
    series, bench_info = load_benchmark(store, pin, manifest, session)
    notes = ["All listings are read from one pinned generation and one price basis; nothing is stitched across runs.",
             "Highlighting is intentionally absent: values are descriptive and no listing is ranked as better."]
    period = {"state": "UNAVAILABLE", "reason": None, "sessions_requested": sessions, "sessions": 0, "start": None, "end": None,
              "calendar_version": calendar.calendar_version if calendar else None,
              "price_basis": p09.chart_price_basis if p09 else None}
    empty_series = {"index_base": 100.0, "dates": [], "values": {}, "benchmark_id": None, "benchmark_values": None}
    chart_series = dict(empty_series)
    common: list[str] = []
    if len(present) < 2:
        period["reason"] = "INSUFFICIENT_LISTINGS"
    elif calendar is None or session not in calendar.sessions:
        period["reason"] = "SESSION_CALENDAR_UNVERIFIED"
    elif p09 is None:
        period["reason"] = "PRICE_BASIS_UNDECLARED"
    else:
        end = calendar.sessions.index(session) + 1
        window_dates = [day.isoformat() for day in calendar.sessions[max(0, end - sessions):end]]
        problem = Prices(present[0], calendar, session, p09).basis_problem(window_dates[0], window_dates[-1])
        closes = {}
        for row in present:
            actions_problem = Prices(row, calendar, session, p09).basis_problem(window_dates[0], window_dates[-1])
            problem = problem or actions_problem
            closes[row["listing_id"]] = {bar["session_date"]: bar.get("close") for bar in (row.get("chart") or [])
                                         if _is_number(bar.get("close")) and bar["close"] > 0}
        if problem:
            period["reason"] = problem
        else:
            common = [day for day in window_dates if all(day in closes[row["listing_id"]] for row in present)]
            if len(common) < 2:
                period["reason"] = "NO_COMMON_SESSIONS"
                common = []
            elif common[-1] != session.isoformat():
                # A chart that stops before the generation session is stale; it is not silently compared as if current.
                period["reason"] = "CHART_ENDS_BEFORE_AS_OF_SESSION"
                notes.append(f"STALE_CHART_BEFORE_ASOF: the latest common session is {common[-1]}, not the generation session {session.isoformat()}.")
                common = []
            else:
                period.update(state="AVAILABLE", sessions=len(common), start=common[0], end=common[-1])
                withheld = {row["listing_id"] for row in present if risk.unexplained_gap([closes[row["listing_id"]][day] for day in common])}
                if withheld:
                    names = ", ".join(row["ticker"] for row in present if row["listing_id"] in withheld)
                    notes.append("SERIES_WITHHELD_IMPOSSIBLE_GAP: " + names + " (an adjacent close ratio above 5x is not a return).")
                chart_series = {"index_base": 100.0, "dates": common, "benchmark_id": None, "benchmark_values": None,
                                "values": {row["listing_id"]: [closes[row["listing_id"]][day] / closes[row["listing_id"]][common[0]] * 100
                                                               for day in common] for row in present if row["listing_id"] not in withheld}}
                if series is not None and all(day in series for day in common):
                    chart_series["benchmark_id"] = bench_info["listing_or_index_id"]
                    chart_series["benchmark_values"] = [series[day] / series[common[0]] * 100 for day in common]
                elif series is not None:
                    notes.append("BENCHMARK_NOT_ALIGNED_TO_ALL_COMMON_SESSIONS: the benchmark line is withheld.")
    sectors = [_classification(row, calendar)[0] for row in present]
    sector_mix = "UNVERIFIED" if not present or missing or any(s is None for s in sectors) else ("SINGLE_SECTOR" if len(set(sectors)) == 1 else "MIXED_SECTORS")
    if missing:
        notes.append("SECTOR_MIX_UNVERIFIED: at least one requested listing is missing from the pinned generation.")
    if sector_mix != "SINGLE_SECTOR":
        notes.append("Listings are not verified to share one sector; composite and relative-strength scores are cohort-relative and are not sector-neutral.")
    cells: dict[str, dict[str, dict]] = {}
    for row in present:
        prices = Prices(row, calendar, session, p09)
        metrics = {m["name"]: m for m in risk_metrics(prices, series, bench_info["listing_or_index_id"])}
        cell = {name: {"value": m["value"], "status": m["status"], "reason": m["reason"]} for name, m in metrics.items()}
        value, return_reason = None, period["reason"]
        if common:
            lookup = {bar["session_date"]: bar["close"] for bar in row["chart"]}
            if risk.unexplained_gap([lookup[day] for day in common]):
                return_reason = "IMPOSSIBLE_GAP_OR_ACTION_UNVERIFIED"
            else:
                value, return_reason = lookup[common[-1]] / lookup[common[0]] - 1, None
        cell["period_return"] = {"value": value, "status": "AVAILABLE" if value is not None else "UNAVAILABLE", "reason": return_reason}
        legacy_total = _legacy(row, p09)[0]
        mismatch = legacy_total["status"] == "MISMATCH"
        for field in ("composite_score", "rs_rank", "last_price"):
            number = row.get(field)
            contradicted = (field == "composite_score" and mismatch) or (field == "rs_rank" and "rs_rank" in legacy_total["headline_contradictions"])
            usable = _is_number(number) and not contradicted
            cell[field] = {"value": number if usable else None, "status": "AVAILABLE" if usable else "UNAVAILABLE",
                           "reason": None if usable else (legacy_total["reason"] if _is_number(number) and contradicted else "MISSING_INPUT")}
        cells[row["listing_id"]] = cell
    spec = [("composite_score", "Composite score (legacy_v1)", "points / 100", True, None),
            ("rs_rank", "Relative-strength rank", "percentile points", True, None),
            ("last_price", "Last price", "INR/share", False, "ABSOLUTE_PRICE_LEVELS_NOT_COMPARABLE"),
            ("period_return", "Return over the aligned period", "fraction", True, None),
            ("volatility_63", "Realized volatility, 63 returns", "fraction (annualized)", True, None),
            ("volatility_252", "Realized volatility, 252 returns", "fraction (annualized)", True, None),
            ("max_drawdown_252", "Maximum drawdown, 252 sessions", "fraction", True, None),
            ("current_drawdown_252", "Current drawdown, 252 sessions", "fraction", True, None),
            ("beta_252", "Beta vs pinned benchmark, 252 returns", "ratio", True, None),
            ("correlation_252", "Correlation vs pinned benchmark, 252 returns", "ratio", True, None),
            ("gap_frequency_126", "Opening-gap frequency, 126 sessions", "fraction of sessions", True, None),
            ("ma50_distance", "Distance from 50-session average", "fraction", True, None),
            ("ma200_distance", "Distance from 200-session average", "fraction", True, None),
            ("average_volume_20", "Average volume, 20 sessions", "shares/session", False, "SHARE_COUNTS_NOT_COMPARABLE_ACROSS_LISTINGS"),
            ("estimated_turnover_20", "Estimated turnover, 20 sessions", "INR/observed session", True, None)]
    rows = [{"metric_id": metric_id, "label": label, "unit": unit, "comparable": comparable, "reason": reason,
             "values": {listing: cells[listing][metric_id] for listing in cells}} for metric_id, label, unit, comparable, reason in spec]
    listings = []
    for row in present:
        sid, sname = _classification(row, calendar)
        listings.append({"listing_id": row["listing_id"], "ticker": row["ticker"], "name": row.get("name"),
                         "raw_sector_label": row.get("sector"), "sector_id": sid, "sector_name": sname})
    data = {"comparison_version": "P09_COMPARE_V1", "aligned_period": period, "listings": listings, "missing": missing,
            "series": chart_series, "rows": rows, "sector_mix": sector_mix, "notes": notes}
    recheck(store, pin)
    return envelope(pin, manifest, published, data)
