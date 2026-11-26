"""The Trend Template checklist shown on a stock page, completed from the scanner's own recorded result.

The frozen scanner (app/signals/trend_template.py) evaluates eight criteria on the scan's price history and records only their weighted sum
(`trend_template_score`) and `trend_template_pass` (= all eight). The per-stock record rebuilds seven of them from stored values (price, moving averages,
52-week range, RS rank), but "200-day MA rising" needs the moving average a month earlier, which is not stored, so it used to be shown as unavailable for
every stock, even where the recorded score and pass flag had counted it (a passing stock listed it as unavailable; a failing stock could show no failing
criterion at all). Its value is not recomputed here: it is read back from the recorded score, which is exact because every criterion has a fixed weight.
Anything that does not add up stays unavailable (None). Display only: no score, pass flag or ranking changes."""
from __future__ import annotations

RISING = "200-day MA rising"
_WEIGHT = 12.5                       # app/signals/trend_template.py _CRITERION_WEIGHTS: every criterion 12.5 (checked by tests/test_tt_criteria.py)
_TOL = 1e-6


def complete(criteria: dict, score, passed) -> dict:
    """a copy of `criteria` with RISING resolved from the recorded score and pass flag when that is exact; otherwise left as it was."""
    out = dict(criteria or {})
    if out.get(RISING) is not None or RISING not in out or score is None:
        return out
    others = [v for k, v in out.items() if k != RISING]
    if len(others) != 7 or any(v is None for v in others):
        return out                                                 # an unknown other criterion: the remainder cannot be attributed
    rest = float(score) - _WEIGHT * sum(1 for v in others if v)
    if abs(rest - _WEIGHT) < _TOL:
        value = True
    elif abs(rest) < _TOL:
        value = False
    else:
        return out                                                 # the record does not add up: never guess
    if passed is not None and bool(passed) != (value and all(others)):
        return out                                                 # contradicts the recorded pass flag: never guess
    out[RISING] = value
    return out
