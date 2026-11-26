"""Reusable leakage audit for panel forecasts (docs/forecasting/final-plan/TREND_RADAR_FINAL_AUTONOMOUS_CODE_WRITER_PROMPT.md section 6). Each check returns a small dict with `status` (PASS / FAIL / NOT_RUN) and evidence; `run_audit`
aggregates them. A study whose audit has any FAIL is void evidence. Data-dependent checks (point-in-time universe, adjusted vs unadjusted prices, vendor drift) cannot run on synthetic data and report NOT_RUN: they are
never silently counted as passed.

Checks implemented here: (1) causality under poisoned future data, (2) matured-label guard, (3) within-date label-shuffle placebo, (4) random-score placebo, (5) planted-future-return detector self-test, (6) time-shift
sensitivity (a feature shifted into the past must not do better than the unshifted one by more than noise)."""
from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace

import numpy as np

from .hindcast import spearman

PRICE_FIELDS = ("close", "open", "high", "low", "raw_close", "volume")
IMPLAUSIBLE_IC = 0.30            # a mean cross-sectional rank IC above this on daily price data is a leak until proven otherwise


def poison_after(panel, cut: int, factor: float = 3.7):
    """a copy of the panel in which every value after session `cut` is replaced by garbage: features at sessions <= cut must not change."""
    d = {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in vars(panel).items()}
    for k in PRICE_FIELDS:
        if k in d:
            d[k][:, cut + 1:] = d[k][:, cut + 1:] * factor if k != "volume" else 9e9
    if "bench" in d:
        d["bench"][cut + 1:] = 5.0
    return SimpleNamespace(**d)


def check_causality(feature_fn: Callable, panel, cut: int) -> dict:
    """features at sessions <= cut computed from the original panel and from the poisoned panel must be identical."""
    a, b = feature_fn(panel), feature_fn(poison_after(panel, cut))
    bad = []
    for name, x in a.items():
        u, v = np.asarray(x)[:, : cut + 1], np.asarray(b[name])[:, : cut + 1]
        same_nan = np.array_equal(np.isnan(u), np.isnan(v))
        if not (same_nan and np.allclose(u[np.isfinite(u)], v[np.isfinite(v)], rtol=1e-9, atol=1e-12)):
            bad.append(name)
    return {"check": "causality", "status": "FAIL" if bad else "PASS", "leaking_features": bad}


def check_matured(train_origins, decision: int, h: int, embargo: int = 1) -> dict:
    """every training origin's label window (origin + 1 .. origin + 1 + h) must end at least `embargo` sessions before the decision session."""
    bad = [int(s) for s in train_origins if s + 1 + h + embargo > decision]
    return {"check": "matured_labels", "status": "FAIL" if bad else "PASS", "unmatured_origins": bad[:10]}


def mean_ic(scores: np.ndarray, labels: np.ndarray, mask: np.ndarray, origins: list[int]) -> float:
    ics = []
    for t in origins:
        m = mask[:, t] & np.isfinite(scores[:, t]) & np.isfinite(labels[:, t])
        if m.sum() >= 20:
            ic = spearman(scores[m, t], labels[m, t])
            if ic is not None:
                ics.append(ic)
    return float(np.mean(ics)) if ics else float("nan")


def check_shuffle_placebo(scores: np.ndarray, labels: np.ndarray, mask: np.ndarray, origins: list[int], n: int = 30, seed: int = 0) -> dict:
    """shuffling the labels within each date must give IC about 0: |mean| within 3 standard errors of the placebo distribution."""
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n):
        shuf = labels.copy()
        for t in origins:
            idx = np.where(mask[:, t] & np.isfinite(labels[:, t]))[0]
            shuf[idx, t] = labels[rng.permutation(idx), t]
        vals.append(mean_ic(scores, shuf, mask, origins))
    v = np.array(vals)
    ok = abs(v.mean()) < 3 * max(v.std(ddof=1) / np.sqrt(n), 1e-6) + 0.01
    return {"check": "shuffle_placebo", "status": "PASS" if ok else "FAIL", "placebo_mean_ic": float(v.mean()), "placebo_sd": float(v.std(ddof=1))}


def check_random_score(labels: np.ndarray, mask: np.ndarray, origins: list[int], seed: int = 0) -> dict:
    rng = np.random.default_rng(seed)
    ic = mean_ic(rng.standard_normal(labels.shape), labels, mask, origins)
    return {"check": "random_score", "status": "PASS" if abs(ic) < 0.05 else "FAIL", "mean_ic": ic}


def flag_implausible(ic: float, limit: float = IMPLAUSIBLE_IC) -> bool:
    return bool(np.isfinite(ic) and ic > limit)


def check_detector_flags_planted_leak(labels: np.ndarray, mask: np.ndarray, origins: list[int]) -> dict:
    """self-test of the audit itself: a score equal to the future label must be flagged as a suspected leak."""
    ic = mean_ic(labels, labels, mask, origins)
    return {"check": "planted_leak_detector", "status": "PASS" if flag_implausible(ic) else "FAIL", "planted_ic": ic}


def check_time_shift(scores: np.ndarray, labels: np.ndarray, mask: np.ndarray, origins: list[int], shift: int = 5, tol: float = 0.02) -> dict:
    """a score available `shift` sessions EARLIER (staler) must not beat the current score by more than `tol`: if it does, the current score is not what it claims, or the label is misaligned."""
    base = mean_ic(scores, labels, mask, origins)
    shifted = np.full_like(scores, np.nan)
    shifted[:, shift:] = scores[:, :-shift]
    stale = mean_ic(shifted, labels, mask, [t for t in origins if t >= shift])
    return {"check": "time_shift", "status": "PASS" if not (np.isfinite(stale) and stale > base + tol) else "FAIL", "ic": base, "ic_stale": stale}


def run_audit(feature_fn: Callable, panel, cut: int, train_origins, decision: int, h: int, scores: np.ndarray | None = None, labels: np.ndarray | None = None,
              mask: np.ndarray | None = None, origins: list[int] | None = None) -> dict:
    results = [check_causality(feature_fn, panel, cut), check_matured(train_origins, decision, h)]
    if scores is not None and labels is not None and mask is not None and origins:
        results += [check_shuffle_placebo(scores, labels, mask, origins), check_random_score(labels, mask, origins), check_detector_flags_planted_leak(labels, mask, origins), check_time_shift(scores, labels, mask, origins)]
    results += [{"check": c, "status": "NOT_RUN", "why": "needs real as-of data"} for c in ("point_in_time_universe", "adjusted_vs_unadjusted_prices", "vendor_drift", "reproduce_from_source_hash")]
    failed = [r["check"] for r in results if r["status"] == "FAIL"]
    return {"status": "FAIL" if failed else "PASS", "failed": failed, "not_run": [r["check"] for r in results if r["status"] == "NOT_RUN"], "results": results}
