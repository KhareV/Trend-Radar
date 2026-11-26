"""Future evaluation interfaces (audit 2026-11-24 I03, I04, I10, I13). EVAL_INTERFACE_V1. They make estimands, weights, provenance and denominators
EXPLICIT; they fit nothing, run no experiment and change no registered endpoint (distmetrics stays exactly as frozen).

I03  size diagnostic: inference.circular_null draws ceil(n/L) circular blocks and truncates at n. When L >= n there is ONE block, so every null
     replicate is a rotation of the same centred series and its mean is 0 to rounding: those null cells cannot stress the mean at that length.
     `null_is_rotation(n, L)` names the degenerate cells; a passing size check over them is a characterisation, not evidence of correct size.
I04  relative loss: the registered statistic is the ratio of means r = mean(d) / mean(B), d = B - C. distmetrics.inference tests d_t + m * mean(B)
     (a constant shift); the per-date alternative d_t + m * B_t has the same mean but variance Var(d) + m^2 Var(B) + 2m Cov(d, B) (+ lagged terms for
     serial data). `PairedLosses` keeps the per-date pairs so either can be computed; neither replaces the frozen interval or decision rule.
I10  range comparison: the legacy D_RISK vs B_HIST comparison changes the SCALE model and the residual POOLING together (LEGACY_COMPARISON_CONFOUNDS).
     `RangeEvalSpec` records scale-model identity, residual-pool membership, fit cutoff, calibration provenance and weights; `check_alignment`
     refuses a pool member whose label matures after the fit cutoff and a comparison whose stock-date supports differ.
I13  point comparison: training target/transform, loss, row vs date weighting, evaluation loss and coverage are fields of `PointEvalSpec`;
     `date_balanced_mae` (simple-return percentage points, each date weighted equally) and `support_counts` (all-eligible, observable,
     candidate-covered, paired, with reconciled denominators)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

VERSION = "EVAL_INTERFACE_V1"


# ---- I03 -----------------------------------------------------------------------------------------------------------------------------------------
def null_is_rotation(n: int, block: int) -> bool:
    """True when circular_null(x, block) can only return rotations of the centred series (one block covers all n)."""
    return math.ceil(n / block) == 1


# ---- I04 -----------------------------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class PairedLosses:
    dates: tuple[str, ...]
    baseline: tuple[float, ...]          # B_t (e.g. L_HIST per date)
    candidate: tuple[float, ...]         # C_t (e.g. L_DRISK per date)

    def __post_init__(self):
        if not (len(self.dates) == len(self.baseline) == len(self.candidate)) or len(set(self.dates)) != len(self.dates):
            raise ValueError("paired per-date losses need one baseline and one candidate loss per distinct date")

    def d(self) -> np.ndarray:
        return np.asarray(self.baseline, float) - np.asarray(self.candidate, float)

    def ratio_of_means(self) -> float:
        """the registered relative-loss statistic r = mean(B - C) / mean(B)."""
        return float(self.d().mean() / np.mean(self.baseline))

    def shifted_constant(self, margin: float) -> np.ndarray:
        """the series the frozen inference tests: d_t + margin * mean(B)."""
        return self.d() + margin * float(np.mean(self.baseline))

    def shifted_per_date(self, margin: float) -> np.ndarray:
        """the per-date alternative: d_t + margin * B_t (same mean, different variance). Reported only; never substituted for the frozen rule."""
        return self.d() + margin * np.asarray(self.baseline, float)


# ---- I10 -----------------------------------------------------------------------------------------------------------------------------------------
LEGACY_COMPARISON_CONFOUNDS = ("scale model (ridge risk forecast vs the stock's own trailing dispersion)",
                               "residual pooling (standardised residuals pooled across all usable stock-origins vs one stock's own trailing history)",
                               "calibration provenance (same-fit residuals of the risk model vs no fit)",
                               "row weighting of the residual bank (origins with more names weigh more) vs date-equal loss weighting")


@dataclass(frozen=True)
class RangeEvalSpec:
    candidate: str
    scale_model: str                     # e.g. "RIDGE_RISK@<weights sha>", "OWN_HISTORY"
    pool: str                            # "POOLED_STANDARDISED" | "OWN_HISTORY" | ...
    fit_cutoff_session: int              # the last session whose information the fit may use
    calibration: str                     # "SAME_FIT_RESIDUALS" | "CROSS_FITTED" | "NONE"
    pool_weights: str                    # "ROW" | "DATE_EQUAL"
    loss_weights: str = "DATE_EQUAL"
    pool_members: tuple[tuple[str, int], ...] = field(default_factory=tuple)      # (stock, origin session) rows in the residual bank
    horizon: int = 20


def check_alignment(spec: RangeEvalSpec, support: set[tuple[str, int]], comparator_support: set[tuple[str, int]]) -> list[str]:
    """problems that make a range comparison non-chronological or unmatched (empty list = aligned)."""
    out = []
    late = [m for m in spec.pool_members if m[1] + 1 + spec.horizon > spec.fit_cutoff_session]
    if late:
        out.append(f"{len(late)} residual-pool rows mature after the fit cutoff (first: {late[0]})")
    if support != comparator_support:
        out.append(f"supports differ: {len(support - comparator_support)} rows only in the candidate, {len(comparator_support - support)} only in the comparator")
    if spec.pool_weights != spec.loss_weights:
        out.append(f"the residual bank is weighted by {spec.pool_weights} but the loss by {spec.loss_weights}")
    return out


def pool_weights(names_per_origin: dict[int, int], mode: str) -> dict[int, float]:
    """total weight of each origin in a residual bank: ROW (each stock-origin row equal: origins with more names weigh more) or DATE_EQUAL."""
    if mode == "ROW":
        tot = sum(names_per_origin.values())
        return {o: n / tot for o, n in names_per_origin.items()}
    if mode == "DATE_EQUAL":
        return {o: 1.0 / len(names_per_origin) for o in names_per_origin}
    raise ValueError(mode)


# ---- I13 -----------------------------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class PointEvalSpec:
    target: str = "SIMPLE_RETURN_PP"              # what is scored
    train_transform: str = "LOG_RETURN_CLIPPED_0.5_99.5"
    train_loss: str = "SQUARED"
    train_weighting: str = "ROW"                  # pooled stock rows (the legacy Trainer) or "DATE"
    eval_loss: str = "ABSOLUTE"
    eval_weighting: str = "DATE_EQUAL"

    def mismatches(self) -> list[str]:
        out = []
        if self.train_weighting == "ROW" and self.eval_weighting == "DATE_EQUAL":
            out.append("trained on pooled rows, evaluated with equal date weights: dates with larger rosters weigh more in training")
        if self.train_loss != self.eval_loss:
            out.append(f"trained on {self.train_loss.lower()} loss, evaluated on {self.eval_loss.lower()} loss")
        if not self.train_transform.startswith(self.target.split("_")[0]):
            out.append(f"training target transform {self.train_transform} differs from the scored target {self.target}")
        return out


def date_balanced_mae(dates, y_pp, yhat_pp) -> float:
    """mean over dates of the mean absolute error within each date (simple-return percentage points), over rows with both values finite."""
    d = np.asarray(dates)
    e = np.abs(np.asarray(y_pp, float) - np.asarray(yhat_pp, float))
    ok = np.isfinite(e)
    per = [e[ok & (d == x)].mean() for x in dict.fromkeys(d[ok].tolist())]
    return float(np.mean(per)) if per else float("nan")


def row_pooled_mae(y_pp, yhat_pp) -> float:
    e = np.abs(np.asarray(y_pp, float) - np.asarray(yhat_pp, float))
    return float(np.nanmean(e))


def support_counts(eligible: np.ndarray, observed: np.ndarray, candidate: np.ndarray, comparator: np.ndarray) -> dict:
    """distinct, reconciled denominators: all eligible rows; observable (outcome known); candidate-covered; paired (observable and both forecasts)."""
    e = np.asarray(eligible, bool)
    o, c, k = e & np.asarray(observed, bool), e & np.asarray(candidate, bool), e & np.asarray(comparator, bool)
    paired = o & c & k
    out = {"all_eligible": int(e.sum()), "observable": int(o.sum()), "unobservable": int((e & ~o).sum()), "candidate_covered": int(c.sum()), "comparator_covered": int(k.sum()),
           "paired": int(paired.sum()), "observable_not_paired": int((o & ~paired).sum())}
    assert out["observable"] + out["unobservable"] == out["all_eligible"] and out["paired"] + out["observable_not_paired"] == out["observable"]
    return out
