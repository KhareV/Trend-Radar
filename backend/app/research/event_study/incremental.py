"""P17 descriptive chronological baseline/context comparison, never a production model.
Train-only least squares; matching uses known technical inputs; future outcomes never
choose a control. Predictions and ablations are compared on the same observed rows.
"""
from __future__ import annotations
import math
import numpy as np
from app.research.lab import stats
from app.research.archive_contracts import digest_json


def fit(rows: list[dict], context: bool) -> list[float] | None:
    p = 3 if context else 2
    if len(rows) < p + 2:
        return None
    x = np.array([[1., r['technical_value'], r['context']] if context else [1., r['technical_value']] for r in rows], dtype=float)
    y = np.array([r['car'] for r in rows], dtype=float)
    if not np.isfinite(x).all() or not np.isfinite(y).all() or np.linalg.matrix_rank(x) < p:
        return None
    return np.linalg.lstsq(x, y, rcond=None)[0].tolist()


def mse(rows: list[dict], coef: list[float] | None, *, ablate: bool = False) -> float | None:
    if coef is None or not rows:
        return None
    values = []
    for r in rows:
        prediction = coef[0] + coef[1] * r['technical_value']
        if len(coef) == 3 and not ablate:
            prediction += coef[2] * r['context']
        values.append((r['car'] - prediction) ** 2)
    return stats.mean(values)


def compare(train: list[dict], evaluation: list[dict], seeds: list[int]) -> dict:
    baseline, added = fit(train, False), fit(train, True)
    b, c, a = mse(evaluation, baseline), mse(evaluation, added), mse(evaluation, added, ablate=True)
    controls = []
    for seed in seeds:
        # Descriptive row permutation diagnostic only, not a valid dependence-aware null test.
        # It never determines significance or releases a p-value.
        rng = stats.rng_for(seed, 'p17_context_control')
        tr = [dict(r) for r in train]
        ev = [dict(r) for r in evaluation]
        for rows in (tr, ev):
            values = [r['context'] for r in rows]
            rng.shuffle(values)
            for r, value in zip(rows, values): r['context'] = value
        v = mse(ev, fit(tr, True))
        if b is not None and v is not None: controls.append(b - v)
    state = 'AVAILABLE' if b is not None and c is not None else 'INSUFFICIENT_SAMPLE'
    return {'state': state, 'reason': None if state == 'AVAILABLE' else 'TOO_FEW_OR_RANK_DEFICIENT_TRAIN_OR_EVALUATION_ROWS',
            'technical_mse': b, 'context_mse': c, 'delta_mse': b - c if b is not None and c is not None else None,
            'ablation_mse': a, 'negative_control_delta_mse': controls, 'train_rows': len(train), 'evaluation_rows': len(evaluation),
            'technical_coefficients': baseline, 'context_coefficients': added,
            'definition': 'Mean squared CAR prediction error on identical observed rows; delta=technical-only MSE minus context-added MSE. Coefficients fitted only on preceding train rows.',
            'qualification': 'Descriptive chronological synthetic comparison; context is event-presence versus a pre-outcome technical match. Not validated incremental predictive value or causality.'}
