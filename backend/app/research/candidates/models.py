"""P18 interpretable candidate models: feature construction, fitting, serialisation, deterministic rehydration and inference.

Leakage rules enforced here (each has an executable test):
* a feature on date d is built from the cross-section AT date d only (sector-relative robust z); no global/historical scaling, no future cross-sectional rank;
* every fitted quantity (column means/scales, intercept, coefficients, missingness medians, regime threshold, drift fingerprint) comes from the TRAINING rows passed to ``fit``;
* the frozen artifact is applied to later dates unchanged; ``predict`` never refits and never reads labels.
Missing inputs are explicit: a row with a missing feature is dropped (DROP_ROW) or, under TRAIN_MEDIAN_PLUS_INDICATOR, receives the TRAINING median plus an indicator column that
carries the fact that it was missing. Nothing is silently neutral.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from app.research.archive_contracts import digest_json
from app.research.candidates import numeric as N
from app.research.candidates.contracts import MODELS_VERSION, NORMALIZATION_VERSION, CandidateError

ARTIFACT_KEYS = {"model_version", "normalization_version", "method", "params", "features", "clip_c", "sector_policy", "min_cohort", "missing_policy", "fit", "regimes", "train_fingerprint",
                 "event_lookback_sessions", "artifact_hash"}


@dataclass
class FeatureRow:
    """One listing on one decision date: sector-relative z per factor (None = unavailable), plus the optional event flag."""
    date_index: int
    listing_id: str
    z: dict[str, float | None]
    rk: dict[str, float | None] | None = None
    event: float | None = None
    vol: float | None = None


def build_date_features(listings: Sequence[str], sectors: Mapping[str, str | None], raw: Mapping[str, Mapping[str, float | None]], names: Sequence[str], *, clip_c: float, min_cohort: int,
                       sector_policy: str, date_index: int, events: Mapping[str, float] | None = None, vol: float | None = None) -> tuple[list[FeatureRow], dict[str, dict[str, str]], dict[str, dict[str, int]]]:
    """Feature rows for one date plus per-factor suppression reasons {factor: {listing: reason}} and cohort sizes {factor: {group: n}}."""
    zs: dict[str, dict[str, float | None]] = {}
    rks: dict[str, dict[str, float | None]] = {}
    reasons: dict[str, dict[str, str]] = {}
    sizes: dict[str, dict[str, int]] = {}
    for f in names:
        z, why, size = N.sector_relative(listings, sectors, {lid: raw.get(lid, {}).get(f) for lid in listings}, clip_c=clip_c, min_cohort=min_cohort, sector_policy=sector_policy)
        zs[f], reasons[f], sizes[f] = z, why, size
        rks[f] = N.sector_relative(listings, sectors, {lid: raw.get(lid, {}).get(f) for lid in listings}, clip_c=clip_c, min_cohort=min_cohort, sector_policy=sector_policy, mode="rank")[0]
    rows = [FeatureRow(date_index, lid, {f: zs[f][lid] for f in names}, {f: rks[f][lid] for f in names}, None if events is None else float(events.get(lid, 0.0)), vol) for lid in sorted(listings)]
    return rows, reasons, sizes


def _vector(row: FeatureRow, features: Sequence[str], medians: Mapping[str, float] | None, event: bool) -> list[float] | None:
    """Model input for one row; None when the row cannot be scored under the artifact's missing policy (never a neutral fill)."""
    out: list[float] = []
    indicators: list[float] = []
    for f in features:
        v = row.z.get(f)
        if v is None:
            if medians is None:
                return None
            out.append(medians[f])
            indicators.append(1.0)
        else:
            out.append(v)
            indicators.append(0.0)
    if medians is not None:
        out.extend(indicators)
    if event:
        if row.event is None:
            return None
        out.append(row.event)
    return out


def equal_weight_score(row: FeatureRow, features: Sequence[str]) -> float | None:
    """SECTOR_REL_ROBUST_Z: equal-weight mean of clipped sector-relative z. Requires every feature (no imputation, no neutral fill)."""
    vals = [row.z.get(f) for f in features]
    if any(v is None for v in vals):
        return None
    return math.fsum(vals) / len(vals)


def baseline_rank_score(row: FeatureRow, features: Sequence[str]) -> float | None:
    """The strong simple deterministic BASELINE: equal-weight mean of tie-averaged sector-relative percentile ranks. No fitting, no clipping, no imputation."""
    vals = [(row.rk or {}).get(f) for f in features]
    if any(v is None for v in vals):
        return None
    return math.fsum(vals) / len(vals)


def _targets(rows: Sequence[FeatureRow], labels: Mapping[int, Mapping[str, float]]) -> list[float | None]:
    """Cross-sectional percentile rank of the forward return, centred to (-0.5, 0.5), computed per date over ALL labelled listings of that date (scored or not)."""
    out: dict[tuple[int, str], float] = {}
    for d, lab in labels.items():
        ids = sorted(lab)
        for lid, p in zip(ids, N.rank_pct([lab[i] for i in ids])):
            out[(d, lid)] = p - 0.5
    return [out.get((r.date_index, r.listing_id)) for r in rows]


def fit(method: str, params: Mapping[str, Any], rows: Sequence[FeatureRow], labels: Mapping[int, Mapping[str, float]], *, features: Sequence[str], clip_c: float, sector_policy: str, min_cohort: int,
        missing_policy: str, event_lookback_sessions: int | None = None, train_window: Sequence[int] | None = None) -> dict:
    """Fit on TRAINING rows only and return the JSON-serialisable, hash-sealed artifact. ``labels`` must contain only dates whose outcome windows end inside the training segment."""
    event = method == "RIDGE_RANK_EVENT"
    base = {"model_version": MODELS_VERSION, "normalization_version": NORMALIZATION_VERSION, "method": method, "params": dict(params), "features": list(features), "clip_c": clip_c,
            "sector_policy": sector_policy, "min_cohort": min_cohort, "missing_policy": missing_policy, "event_lookback_sessions": event_lookback_sessions}
    train_dates = sorted({r.date_index for r in rows})
    fingerprint = train_fingerprint(rows, features)
    if method == "SECTOR_REL_ROBUST_Z":
        art = {**base, "fit": {"kind": "NONE_DETERMINISTIC", "train_window": list(train_window) if train_window else None, "n_train_dates": len(train_dates)}, "regimes": None, "train_fingerprint": fingerprint}
        art["artifact_hash"] = digest_json({k: v for k, v in art.items() if k != "artifact_hash"})
        return art
    medians = None
    if missing_policy == "TRAIN_MEDIAN_PLUS_INDICATOR":
        medians = {}
        for f in features:
            present = [r.z[f] for r in rows if r.z.get(f) is not None]
            if not present:
                raise CandidateError("TRAINING_FEATURE_ALL_MISSING", 422, f)
            medians[f] = N.median(present)
    y_all = _targets(rows, labels)
    groups: dict[str, list[tuple[list[float], float]]] = {}
    threshold = None
    if method == "REGIME_RIDGE":
        by_date = {r.date_index: r.vol for r in rows if r.vol is not None}
        if len(by_date) < 4:
            raise CandidateError("REGIME_TRAIN_INSUFFICIENT", 422, "fewer than four training dates with a known volatility regime")
        threshold = N.median(list(by_date.values()))   # training dates only: the regime boundary never sees a later date
    for r, y in zip(rows, y_all):
        if y is None:
            continue
        x = _vector(r, features, medians, event)
        if x is None:
            continue
        if method == "REGIME_RIDGE":
            if r.vol is None:
                continue
            key = "HIGH" if r.vol > threshold else "LOW"
        else:
            key = "ALL"
        groups.setdefault(key, []).append((x, y))
    need = {"ALL"} if method != "REGIME_RIDGE" else {"LOW", "HIGH"}
    for k in need:
        if len(groups.get(k, [])) < max(10, 3 * (len(features) * (2 if medians is not None else 1) + (1 if event else 0))):
            raise CandidateError("TRAINING_SAMPLE_INSUFFICIENT", 422, f"{k}:{len(groups.get(k, []))}")
    models = {k: N.ridge_fit([g[0] for g in groups[k]], [g[1] for g in groups[k]], float(params["alpha"])) for k in sorted(need)}
    art = {**base, "fit": {"kind": "RIDGE", "train_window": list(train_window) if train_window else None, "n_train_dates": len(train_dates), "n_train_rows": sum(len(g) for g in groups.values()),
                           "medians": medians}, "regimes": {"threshold": threshold, "vol_lookback": params.get("vol_lookback"), "models": models} if method == "REGIME_RIDGE" else {"threshold": None, "vol_lookback": None, "models": models},
           "train_fingerprint": fingerprint}
    art["artifact_hash"] = digest_json({k: v for k, v in art.items() if k != "artifact_hash"})
    return art


def verify(artifact: Mapping[str, Any]) -> None:
    """Raise ARTIFACT_INTEGRITY_FAILED unless the artifact is exactly the sealed object (unknown keys, edited coefficients and swapped hashes all fail)."""
    if not isinstance(artifact, Mapping) or set(artifact) != ARTIFACT_KEYS:
        raise CandidateError("ARTIFACT_INTEGRITY_FAILED", 503, "shape")
    if artifact["artifact_hash"] != digest_json({k: v for k, v in artifact.items() if k != "artifact_hash"}):
        raise CandidateError("ARTIFACT_INTEGRITY_FAILED", 503, "hash")
    if artifact["model_version"] != MODELS_VERSION or artifact["normalization_version"] != NORMALIZATION_VERSION:
        raise CandidateError("ARTIFACT_VERSION_MISMATCH", 409)


def predict(artifact: Mapping[str, Any], rows: Sequence[FeatureRow]) -> dict[str, float | None]:
    """Deterministic scores for ONE date (keyed by listing) from a verified artifact. A row that cannot be scored gets None."""
    verify(artifact)
    features = artifact["features"]
    out: dict[str, float | None] = {r.listing_id: None for r in rows}
    method = artifact["method"]
    if method == "SECTOR_REL_ROBUST_Z":
        for r in rows:
            out[r.listing_id] = equal_weight_score(r, features)
        return out
    medians = artifact["fit"]["medians"]
    event = method == "RIDGE_RANK_EVENT"
    models = artifact["regimes"]["models"]
    threshold = artifact["regimes"]["threshold"]
    for r in rows:
        x = _vector(r, features, medians, event)
        if x is None:
            continue
        if method == "REGIME_RIDGE":
            if r.vol is None:
                continue
            key = "HIGH" if r.vol > threshold else "LOW"
        else:
            key = "ALL"
        out[r.listing_id] = N.ridge_predict(models[key], [x])[0]
    return out


def train_fingerprint(rows: Sequence[FeatureRow], features: Sequence[str]) -> dict:
    """Frozen distribution summary of the TRAINING inputs, used later (and only later) to measure drift: quantile edges and missing rate per factor, rows per date, volatility median/MAD."""
    per = {}
    for f in features:
        present = [r.z[f] for r in rows if r.z.get(f) is not None]
        edges = sorted(set(N.quantile_edges(present))) if len(present) >= 20 else []
        per[f] = {"missing_rate": 0.0 if not rows else 1 - len(present) / len(rows), "edges": edges or None, "shares": N.bin_shares(edges, present) if edges else None, "n": len(present)}
    dates = {}
    for r in rows:
        dates[r.date_index] = dates.get(r.date_index, 0) + 1
    vols = [v for v in {r.date_index: r.vol for r in rows if r.vol is not None}.values()]
    med = N.median(vols) if vols else None
    mad = (N.median([abs(v - med) for v in vols]) * N.MAD_TO_SIGMA) if vols else None
    return {"factors": per, "mean_rows_per_date": None if not dates else N.mean(list(dates.values())), "n_dates": len(dates), "vol_median": med, "vol_mad": mad}
