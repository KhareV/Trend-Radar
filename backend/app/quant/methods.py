"""Immutable method registry and literal legacy baseline."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from app import config

FACTOR_IDS = (
    "rs_rank", "momentum_12_1", "trend_template", "vcp", "mansfield_stage2",
    "high_proximity", "frog_in_pan", "risk_adjusted_momentum", "volume_surge", "adx",
)
_WEIGHTS = (0.25, 0.15, 0.20, 0.10, 0.05, 0.05, 0.05, 0.08, 0.04, 0.03)
_RS_WEIGHTS = (("3m", 0.40), ("6m", 0.20), ("9m", 0.20), ("12m", 0.20))
_CONFIG_KEYS = (
    "UNIVERSE", "SIGNAL_WEIGHTS", "RS_WEIGHTS", "PERIOD_TRADING_DAYS",
    "TT_MIN_RS_RANK", "TT_MIN_ABOVE_52WK_LOW", "TT_MAX_BELOW_52WK_HIGH",
    "TT_MA200_LOOKBACK_DAYS", "VCP_LOOKBACK_DAYS", "VCP_MIN_CONTRACTIONS",
    "VCP_MAX_CONTRACTION_PCT", "VCP_TIGHTENING_TOLERANCE", "VCP_VOLUME_TIGHTENING",
    "VCP_PIVOT_LOOKBACK_DAYS", "VOLUME_LOOKBACK_DOWN_DAYS", "VOLUME_SURGE_MULTIPLIER",
    "ADX_PERIOD", "ADX_TRENDING_FLOOR", "ADX_STRONG_TREND", "FIP_LOOKBACK_DAYS",
    "RISK_ANNUALIZATION_FACTOR", "RISK_FREE_RATE_ANNUAL", "MANSFIELD_MA_PERIOD",
)
# Re-pinned 10 Nov 2026 (ADR-RC-01). scanner.py gained member accounting (a security with no score is no longer counted as scanned) and universe.py carries the ISIN. NO formula changed:
# signals/*.py and data/fetcher.py are byte-identical to the original commit, and tests/test_legacy_v1_scoring_unchanged.py proves every score record equals the ORIGINAL scanner's on identical data.
# Previous pin (original commit 3978dbb): fa49fe30d90937d4743b65b360ebcee616e206bb7fcb5cb02586b1db857fa580
LEGACY_SOURCE_SHA256 = "7da35550fbfab23fa2909879bc9258c2fb81d5d37ea2be9df7e2390abe2d0551"
LEGACY_CONFIG_SHA256 = "57b27a0d186b2467d98cb96fd259666f39a06a27c5452ee8c1161695915844b0"


@dataclass(frozen=True)
class FactorDefinition:
    factor_id: str
    inputs: tuple[str, ...]
    lookback_sessions: str
    raw_unit: str
    score_rule: str
    missing_rule: str


FACTOR_DEFINITIONS = (
    FactorDefinition("rs_rank", ("adjusted close", "universe cohort"), "63/126/189/252", "weighted return fraction", "cohort rank 1–99 mapped to 0–100", "no valid cohort or prices"),
    FactorDefinition("momentum_12_1", ("adjusted close", "universe cohort"), "252 to 21 gap; legacy requires >=254 closes", "return fraction", "cohort percentile 0–100", "insufficient history or cohort"),
    FactorDefinition("trend_template", ("adjusted close", "RS rank"), "200 MA, 22 slope, 252 high/low", "eight booleans", "12.5 per passed criterion", "insufficient history or RS rank"),
    FactorDefinition("vcp", ("OHLC", "volume"), "up to 126", "contraction fraction", "swing/volume quality 0–100", "missing volume or short series"),
    FactorDefinition("mansfield_stage2", ("adjusted stock close", "aligned benchmark close"), "150 MA, 22 slope, 252 RS", "relative ratio", "stage base plus RS bonus", "benchmark absent or misaligned"),
    FactorDefinition("high_proximity", ("adjusted close",), "up to 252", "range fraction", "fraction × 100", "invalid or flat price range"),
    FactorDefinition("frog_in_pan", ("adjusted close",), "252 with 21 skip", "information discreteness", "50 − ID × 50", "insufficient history"),
    FactorDefinition("risk_adjusted_momentum", ("adjusted close",), "up to 126; >=20 returns", "annualized return/vol", "clip((ratio+3)/6×100)", "zero volatility or short series"),
    FactorDefinition("volume_surge", ("close", "volume"), "21 volume; 10 pivot", "volume ratio", "pocket pivot or surge tiers", "missing/zero reference volume"),
    FactorDefinition("adx", ("high", "low", "close"), "14 plus 10", "ADX index", "piecewise floor 20/strong 40", "short or invalid OHLC"),
)

CANDIDATE_MIN_LOOKBACK = {
    "rs_rank": 253, "momentum_12_1": 253, "trend_template": 222, "vcp": 60,
    "mansfield_stage2": 253, "high_proximity": 252, "frog_in_pan": 253,
    "risk_adjusted_momentum": 126, "volume_surge": 21, "adx": 24,
}


def _digest(value: object) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def current_config_hash() -> str:
    return _digest({name: getattr(config, name) for name in _CONFIG_KEYS})


def current_source_hash() -> str:
    root = Path(__file__).resolve().parents[1]
    paths = [root / "scanner.py", root / "data/fetcher.py", root / "data/universe.py",
             *sorted((root / "signals").glob("*.py"))]
    digest = sha256()
    for path in paths:
        digest.update(("app/" + str(path.relative_to(root))).encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def candidate_source_hash() -> str:
    root = Path(__file__).resolve().parent
    digest = sha256()
    for name in ("attribution.py", "eligibility.py", "oracles.py", "shadow.py", "types.py"):
        digest.update(name.encode())
        digest.update(b"\0")
        digest.update((root / name).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def verify_legacy_source() -> None:
    if current_source_hash() != LEGACY_SOURCE_SHA256 or current_config_hash() != LEGACY_CONFIG_SHA256:
        raise RuntimeError("legacy_v1 formula/config changed; mint a new method ID and golden fixtures")


@dataclass(frozen=True)
class Methodology:
    method_id: str
    description: str
    price_basis: str
    cohort_policy: str
    factor_weights: Mapping[str, float]
    rs_return_weights: Mapping[str, float]
    code_hash: str
    config_hash: str
    enabled: bool
    approved_at: str | None = None

    def __post_init__(self) -> None:
        weights = dict(self.factor_weights)
        if tuple(weights) != FACTOR_IDS or not all(math.isfinite(x) and x >= 0 for x in weights.values()):
            raise ValueError("methodology factor order/weights invalid")
        if abs(sum(weights.values()) - 1.0) > 1e-12:
            raise ValueError("factor weights must sum to one")
        object.__setattr__(self, "factor_weights", MappingProxyType(weights))
        object.__setattr__(self, "rs_return_weights", MappingProxyType(dict(self.rs_return_weights)))

    def as_dict(self) -> dict[str, object]:
        return {"method_id": self.method_id, "description": self.description,
                "price_basis": self.price_basis, "cohort_policy": self.cohort_policy,
                "factor_weights": dict(self.factor_weights), "rs_return_weights": dict(self.rs_return_weights),
                "code_hash": self.code_hash, "config_hash": self.config_hash,
                "enabled": self.enabled, "approved_at": self.approved_at}


LEGACY_V1 = Methodology(
    "legacy_v1", "Byte-preserved v1 scanner/composite; neutral fallbacks remain historical behavior.",
    "VENDOR_ADJUSTED/UNKNOWN_VINTAGE", "configured_universe_at_scan_time_not_PIT",
    dict(zip(FACTOR_IDS, _WEIGHTS)), dict(_RS_WEIGHTS),
    LEGACY_SOURCE_SHA256, LEGACY_CONFIG_SHA256, True,
)
CANDIDATE_COVERAGE_V1 = Methodology(
    "candidate_coverage_v1", "Fixture-only missingness-aware shadow method; never published.",
    "RECONSTRUCTED_AS_KNOWN", "verified_as_known_cohort_required",
    dict(zip(FACTOR_IDS, _WEIGHTS)), dict(_RS_WEIGHTS),
    candidate_source_hash(), _digest({"weights": _WEIGHTS, "rs_weights": _RS_WEIGHTS,
                                     "factor_definitions": [asdict(item) for item in FACTOR_DEFINITIONS],
                                     "minimum_lookbacks": CANDIDATE_MIN_LOOKBACK}), False,
)


def methodology_registry() -> dict[str, Methodology]:
    return {method.method_id: method for method in (LEGACY_V1, CANDIDATE_COVERAGE_V1)}


def legacy_reproduce(scores: Mapping[str, float]):
    """Call the original composite implementation after checking its frozen source."""
    verify_legacy_source()
    if set(scores) != set(FACTOR_IDS) or any(not math.isfinite(float(x)) for x in scores.values()):
        raise ValueError("legacy reproduction requires ten finite scores")
    from app.signals.composite import compute_composite
    return compute_composite(
        rs_score=scores["rs_rank"], momentum_12_1_score=scores["momentum_12_1"],
        trend_template_score=scores["trend_template"], vcp_score=scores["vcp"],
        mansfield_score=scores["mansfield_stage2"], high_proximity_score=scores["high_proximity"],
        fip_score=scores["frog_in_pan"], risk_adj_score=scores["risk_adjusted_momentum"],
        volume_score=scores["volume_surge"], adx_score=scores["adx"],
    )
