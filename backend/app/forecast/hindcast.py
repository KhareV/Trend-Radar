"""Historical hindcast on the saved real panel. Evidence grade: RECONSTRUCTED_PRICE_HINDCAST (old prices fetched today, current-survivor universe) -- never TRUE_PIT_REPLAY.

Invariants enforced in code, each with a test:
  * a forecast origin t sees only columns <= t (`AsOfView` is built from a SLICE; later columns do not exist for it, so a feature cannot read them);
  * a training label of origin j exists only if its window ended (j+1+H+EMBARGO <= t); `label_cc` raises LabelNotMature otherwise;
  * the statistical label (close t+1 -> close t+1+H) and the executable proxy (open t+1 -> close t+H) are different quantities and are never mixed;
  * predictions and outcomes are separate, hash-chained, append-only records; nothing is rewritten after the outcome is known.
Estimators are small numpy implementations with FIXED pre-registered hyper-parameters (docs/forecasting/preregistration.json): no tuning, no library fitting."""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

import warnings

import numpy as np
from scipy.stats import rankdata

warnings.filterwarnings("ignore", message="All-NaN slice encountered", category=RuntimeWarning)

from .research import holm, t_pvalue
from .targets import CORPORATE_ACTION_BREAK, Panel

EMBARGO = 1
WARMUP = 126
MIN_TRAIN_ORIGINS = 8
MIN_EFFECTIVE_BLOCKS = 6
TOP_K = 20
MIN_TRADED_VALUE_INR = 1.0e7        # Rs1 crore median daily traded value over the last 63 sessions
FEATURES = ("mom63", "mom126_skip21", "rev5", "lowvol63", "prox126")
EVIDENCE_GRADE = "RECONSTRUCTED_PRICE_HINDCAST"


class LabelNotMature(ValueError):
    pass


@dataclass(frozen=True)
class Data:
    dates: tuple[str, ...]
    tickers: tuple[str, ...]
    open: np.ndarray       # N x D, NaN where there is no usable bar
    close: np.ndarray
    volume: np.ndarray


def to_data(panel: Panel, volumes: dict[str, dict[str, float]] | None = None) -> Data:
    tickers = tuple(sorted(panel.closes))
    f = lambda rows: np.array([[np.nan if v is None else float(v) for v in rows[t]] for t in tickers], dtype=float)      # noqa: E731
    vol = np.full((len(tickers), len(panel.dates)), np.nan)
    if volumes:
        for a, t in enumerate(tickers):
            v = volumes.get(t) or {}
            for b, d in enumerate(panel.dates):
                x = v.get(d)
                if isinstance(x, (int, float)) and x >= 0:
                    vol[a, b] = float(x)
    return Data(tuple(panel.dates), tickers, f(panel.opens), f(panel.closes), vol)


class AsOfView:
    """Everything a model may know at the close of session `last`. Built from slices, so later sessions are not reachable."""
    def __init__(self, data: Data, last: int):
        self.last = last
        self.dates = data.dates[: last + 1]
        self.tickers = data.tickers
        self.close = data.close[:, : last + 1].copy()
        self.open = data.open[:, : last + 1].copy()
        self.volume = data.volume[:, : last + 1].copy()

    def label_cc(self, origin: int, h: int) -> np.ndarray:
        """Statistical label of an earlier origin: close(origin+1) -> close(origin+1+h). Raises if its window has not ended by this view's cutoff (or by the embargo)."""
        end = origin + 1 + h
        if end + EMBARGO > self.last:
            raise LabelNotMature(f"label of origin {origin} (h={h}) ends at session {end}; the cutoff is {self.last} with embargo {EMBARGO}")
        return _window_return(self.close, self.close, origin + 1, end)


def _window_return(entry: np.ndarray, exit_: np.ndarray, a: int, b: int) -> np.ndarray:
    """Return from entry[:, a] to exit_[:, b]; NaN if either leg is missing. It does NOT mask corporate-action breaks: callers must apply `_break_mask` themselves."""
    with np.errstate(invalid="ignore", divide="ignore"):
        r = exit_[:, b] / entry[:, a] - 1.0
    return r


def _break_mask(close: np.ndarray, a: int, b: int) -> np.ndarray:
    """True where a close-to-close move inside (a..b] exceeds CORPORATE_ACTION_BREAK. Uses the window's own bars only."""
    seg = close[:, a: b + 1]
    with np.errstate(invalid="ignore", divide="ignore"):
        step = np.abs(seg[:, 1:] / seg[:, :-1] - 1.0)
    return np.nan_to_num(step, nan=0.0).max(axis=1) > CORPORATE_ACTION_BREAK if seg.shape[1] > 1 else np.zeros(close.shape[0], bool)


def features(view: AsOfView) -> tuple[np.ndarray, np.ndarray]:
    """Five as-of features per security at the view's last session -> (X raw N x 5 with NaN where unavailable, median traded value N). Rows with a missing bar in the window,
    or a suspected unadjusted corporate action inside the feature window, are NaN (not imputed)."""
    c, i = view.close, view.last
    n = c.shape[0]
    X = np.full((n, len(FEATURES)), np.nan)
    if i < WARMUP:
        return X, np.full(n, np.nan)
    win = c[:, i - WARMUP: i + 1]
    ok = ~np.isnan(win).any(axis=1) & ~_break_mask(c, i - WARMUP, i)
    with np.errstate(invalid="ignore", divide="ignore"):
        X[:, 0] = c[:, i] / c[:, i - 63] - 1.0
        X[:, 1] = c[:, i - 21] / c[:, i - 126] - 1.0
        X[:, 2] = -(c[:, i] / c[:, i - 5] - 1.0)
        r = np.diff(np.log(c[:, i - 63: i + 1]), axis=1)
        X[:, 3] = -np.nanstd(r, axis=1)
        X[:, 4] = c[:, i] / np.nanmax(c[:, i - 125: i + 1], axis=1)
    X[~ok] = np.nan
    tv = np.nanmedian(c[:, i - 62: i + 1] * view.volume[:, i - 62: i + 1], axis=1) if not np.isnan(view.volume).all() else np.full(n, np.nan)
    return X, tv


def rank_norm(x: np.ndarray) -> np.ndarray:
    """Cross-sectional rank scaled to (-0.5, 0.5) with AVERAGE ranks for ties (a tie must not be broken by ticker order); NaN stays NaN. Computed within one origin only, so no future date contributes."""
    out = np.full(x.shape, np.nan)
    ok = ~np.isnan(x)
    if ok.sum() < 2:
        return out
    out[ok] = (rankdata(x[ok], method="average") - 0.5) / ok.sum() - 0.5
    return out


def rank_features(X: np.ndarray) -> np.ndarray:
    return np.column_stack([rank_norm(X[:, j]) for j in range(X.shape[1])])


def spearman(a: np.ndarray, b: np.ndarray) -> float | None:
    ok = ~(np.isnan(a) | np.isnan(b))
    if ok.sum() < 30:
        return None
    ra, rb = rank_norm(a[ok]), rank_norm(b[ok])
    if ra.std() == 0 or rb.std() == 0:
        return 0.0                  # a constant score (e.g. an elastic net that shrank every weight to zero) carries no ranking information: IC 0, not a missing value
    return float(np.corrcoef(ra, rb)[0, 1])


# --- estimators (fixed hyper-parameters) ------------------------------------------------------------------------------------------------------------------------------------------------------

def _standardise(X: np.ndarray, y: np.ndarray):
    mx, sx = X.mean(0), X.std(0)
    sx = np.where(sx > 0, sx, 1.0)
    sy = y.std() or 1.0
    return (X - mx) / sx, (y - y.mean()) / sy, sx


def ridge_fit(X: np.ndarray, y: np.ndarray, lam: float = 1.0) -> np.ndarray:
    """Ridge on standardised features and target (penalty lam on unit-variance columns); weights are returned in the original rank-feature units."""
    Z, t, sx = _standardise(X, y)
    n, p = Z.shape
    return np.linalg.solve(Z.T @ Z / n + lam * np.eye(p), Z.T @ t / n) / sx


def elastic_net_fit(X: np.ndarray, y: np.ndarray, alpha: float = 0.05, l1: float = 0.5, iters: int = 500) -> np.ndarray:
    """Coordinate-descent elastic net, objective (1/2n)||t - Zw||^2 + alpha*(l1*|w|_1 + (1-l1)/2*|w|_2^2) on standardised features and target; weights returned in rank-feature units."""
    Z, t, sx = _standardise(X, y)
    n, p = Z.shape
    r = t.copy()
    w = np.zeros(p)
    sq = (Z ** 2).mean(0)
    for _ in range(iters):
        moved = 0.0
        for j in range(p):
            r += Z[:, j] * w[j]
            rho = float((Z[:, j] * r).mean())
            new = math.copysign(max(abs(rho) - alpha * l1, 0.0), rho) / (sq[j] + alpha * (1 - l1))
            moved = max(moved, abs(new - w[j]))
            w[j] = new
            r -= Z[:, j] * w[j]
        if moved < 1e-10:
            break
    return w / sx


def logit_ridge_fit(X: np.ndarray, y01: np.ndarray, lam: float = 1.0, iters: int = 25) -> np.ndarray:
    """Ridge logistic regression by Newton steps; returns [intercept, weights]. The intercept is unpenalised."""
    n, p = X.shape
    A = np.column_stack([np.ones(n), X])
    w = np.zeros(p + 1)
    pen = np.diag([0.0] + [lam] * p)
    for _ in range(iters):
        z = np.clip(A @ w, -30, 30)
        mu = 1.0 / (1.0 + np.exp(-z))
        g = A.T @ (mu - y01) + pen @ w
        H = A.T @ (A * (mu * (1 - mu))[:, None]) + pen + 1e-9 * np.eye(p + 1)
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-9:
            break
    return w


def logit_predict(w: np.ndarray, X: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(w[0] + X @ w[1:], -30, 30)))


# --- origins, training sets -----------------------------------------------------------------------------------------------------------------------------------------------------------------

def weekly_origins(dates: tuple[str, ...], first: int = WARMUP) -> list[int]:
    """Index of the first session of each ISO week (from the session calendar actually present), from `first` on."""
    import datetime as _dt
    out, seen = [], set()
    for k, d in enumerate(dates):
        y, w, _ = _dt.date.fromisoformat(d).isocalendar()
        if (y, w) not in seen:
            seen.add((y, w))
            if k >= first:
                out.append(k)
    return out


def training_set(view: AsOfView, origins: list[int], h: int, want_binary: bool = False):
    """Pooled (X ranks, y) from every earlier origin whose label has matured by the view's cutoff. Features of origin j are rebuilt from j's own AsOfView."""
    Xs, ys, raws, dates = [], [], [], []
    full = _Rebuild(view)
    for j in origins:
        if j + 1 + h + EMBARGO > view.last:
            continue
        vj = full.at(j)
        X, tv = features(vj)
        y = view.label_cc(j, h)
        brk = _break_mask(view.close, j + 1, j + 1 + h)
        y = np.where(brk, np.nan, y)
        ok = ~np.isnan(X).any(axis=1) & ~np.isnan(y)
        if ok.sum() < 30:
            continue
        Xr = rank_features(X)[ok]
        yy = y[ok]
        Xs.append(Xr)
        ys.append((yy > 0).astype(float) if want_binary else rank_norm(yy))
        dates.append(j)
    if not Xs:
        return None, None, []
    return np.vstack(Xs), np.concatenate(ys), dates


class _Rebuild:
    """An AsOfView of an earlier origin j <= the parent's cutoff, cut from the parent view (so it can never be later than the parent)."""
    def __init__(self, parent: AsOfView):
        self.p = parent

    def at(self, j: int) -> AsOfView:
        if j > self.p.last:
            raise LabelNotMature("cannot look past the cutoff")
        v = object.__new__(AsOfView)
        v.last, v.dates, v.tickers = j, self.p.dates[: j + 1], self.p.tickers
        v.close, v.open, v.volume = self.p.close[:, : j + 1], self.p.open[:, : j + 1], self.p.volume[:, : j + 1]
        return v


# --- predictors ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

SIGNALS = {"MOM63": 0, "MOM126_21": 1, "REV5": 2, "LOWVOL63": 3, "PROX126": 4}


def predict_scores(name: str, view: AsOfView, Xr: np.ndarray, train_X, train_y, seed_origin: int) -> np.ndarray | None:
    n = Xr.shape[0]
    if name in SIGNALS:
        return Xr[:, SIGNALS[name]].copy()
    if name == "RANDOM_CONTROL":
        return np.random.default_rng(7 + seed_origin).standard_normal(n)
    if train_X is None:
        return None
    ok = ~np.isnan(Xr).any(axis=1)
    out = np.full(n, np.nan)
    if name == "RIDGE_RANK":
        out[ok] = Xr[ok] @ ridge_fit(train_X, train_y)
    elif name == "ELASTICNET_RANK":
        out[ok] = Xr[ok] @ elastic_net_fit(train_X, train_y)
    elif name == "ELASTICNET_SHUFFLED":
        rng = np.random.default_rng(11 + seed_origin)
        y = train_y.copy()
        rng.shuffle(y)                      # a global shuffle destroys the date structure: a no-information control
        out[ok] = Xr[ok] @ elastic_net_fit(train_X, y)
    else:
        raise KeyError(name)
    return out


TRACK_A_MODELS = ("MOM63", "MOM126_21", "REV5", "LOWVOL63", "PROX126", "RIDGE_RANK", "ELASTICNET_RANK", "RANDOM_CONTROL", "ELASTICNET_SHUFFLED")


# --- ledger ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def _canon(o) -> str:
    return json.dumps(o, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Ledger:
    """Append-only hash-chained NDJSON. A record can be verified but not changed without breaking every later hash."""
    def __init__(self, path: Path):
        self.path = Path(path)
        self.head = "0" * 64
        self.count = 0
        if self.path.exists():
            ok, head, n = verify_ledger(self.path)
            if not ok:
                raise ValueError("ledger failed verification; refusing to append")
            self.head, self.count = head, n

    def append(self, record: dict) -> str:
        body = {**record, "prev": self.head}
        digest = hashlib.sha256((self.head + _canon(body)).encode()).hexdigest()
        with open(self.path, "a", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            fh.write(_canon({"body": body, "sha256": digest}) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        self.head, self.count = digest, self.count + 1
        return digest


def verify_ledger(path: Path, expected_head: str | None = None, expected_count: int | None = None) -> tuple[bool, str, int]:
    """Tamper-EVIDENT for edits, reordering and duplicates. A truncation or a full recomputed rewrite verifies unless the caller supplies the head/count recorded elsewhere (docs/forecasting/experiment-registry.json)."""
    ok, head, n = _verify(path)
    if ok and ((expected_head is not None and head != expected_head) or (expected_count is not None and n != expected_count)):
        return False, head, n
    return ok, head, n


def _verify(path: Path) -> tuple[bool, str, int]:
    head, n = "0" * 64, 0
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            body = rec["body"]
            if body.get("prev") != head or hashlib.sha256((head + _canon(body)).encode()).hexdigest() != rec["sha256"]:
                return False, head, n
            head, n = rec["sha256"], n + 1
    except (ValueError, KeyError, OSError):
        return False, head, n
    return True, head, n


# --- statistics ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def hac_mean(xs: list[float], lag: int) -> tuple[float, float | None, float | None]:
    """mean, Newey-West (Bartlett) standard error, t. Returns None for se/t when the series is too short or degenerate."""
    n = len(xs)
    if n < 3:
        return (float(np.mean(xs)) if n else float("nan")), None, None
    a = np.asarray(xs, float)
    m = a.mean()
    d = a - m
    lag = min(lag, n - 1)
    s = float(d @ d) / n
    for k in range(1, lag + 1):
        s += 2.0 * (1 - k / (lag + 1)) * float(d[k:] @ d[:-k]) / n
    if s <= 0:
        return float(m), None, None
    se = math.sqrt(s / n)
    return float(m), se, float(m / se)


def p_one_sided(t: float | None, df: int) -> float | None:
    if t is None:
        return None
    p2 = t_pvalue(abs(t), df)
    return p2 / 2.0 if t > 0 else 1.0 - p2 / 2.0


def effective_blocks(first_origin: int, last_origin: int, h: int) -> int:
    return max(0, (last_origin + 1 + h - first_origin) // h)


def logit_fit_predict(train_X: np.ndarray, train_y01: np.ndarray, Xr: np.ndarray) -> np.ndarray:
    """Track B: P(own cc return > 0) from rank features, fitted on matured training rows only. NaN where a feature is missing."""
    w = logit_ridge_fit(train_X, train_y01)
    out = np.full(Xr.shape[0], np.nan)
    ok = ~np.isnan(Xr).any(axis=1)
    out[ok] = logit_predict(w, Xr[ok])
    return out


def non_overlap_test(xs: list[float], idx: list[int], h: int) -> dict:
    """Conservative check for overlapping horizons: from every starting origin, greedily keep origins at least `h` SESSIONS after the previous kept one (labels then share at most an endpoint; spacing is
    judged on session indices, not on counts, because weekly origins are 4-6 sessions apart), t-test each thinned series (df = n-1) and report the spread of p. With only a handful of thinned points the
    test has almost no power: it is a guard against HAC over-confidence, not a replacement."""
    ps, ns = [], []
    for start in [k for k in range(len(xs)) if idx[k] - idx[0] < max(1, h)]:           # every distinct starting phase within the first h sessions
        keep, last = [], None
        for x, i in zip(xs[start:], idx[start:]):
            if last is None or i - last >= h:
                keep.append(x)
                last = i
        if len(keep) < 3:
            continue
        a = np.asarray(keep, float)
        sd = a.std(ddof=1)
        if sd == 0:
            continue
        ps.append(p_one_sided(float(a.mean() / (sd / math.sqrt(len(a)))), len(a) - 1))
        ns.append(len(a))
    if not ps:
        return {"n_per_offset": 0, "median_p": None, "max_p": None}
    return {"n_per_offset": int(np.median(ns)), "median_p": float(np.median(ps)), "max_p": float(max(ps))}


def conservative_p(xs: list[float], idx: list[int], h: int, lag: int) -> float | None:
    """The p-value that feeds multiple-testing control: the LARGER of the HAC p and the worst thinned p. HAC with a few overlapping origins is badly oversized (16% at nominal 5% in a 12-origin null)."""
    _, _, t = hac_mean(xs, lag)
    p_hac = p_one_sided(t, len(xs) - 1)
    thin = non_overlap_test(xs, idx, h)["max_p"]
    cands = [p for p in (p_hac, thin) if p is not None]
    return max(cands) if cands else None
