"""Forecast foundation: explicit targets, honest historical evaluation, and an immutable forward-prediction log.

A forecast is only ever shown when a model has been estimated on valid data and its evaluation status is disclosed. The frozen legacy_v1 composite stays the permanent benchmark: it is a
historical technical ranking, never a calibrated expected return. Where the available data cannot support estimation the answer is NO_VALID_FORECAST with the specific reason."""
