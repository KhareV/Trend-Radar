# EXPERIMENT REGISTRY PLAN

Existing machinery to keep: hash-frozen pre-registration JSON (`sha256_of_body_without_hash`, recomputed, not trusted), amendment files that apply to a named hash, `docs/forecasting/model-registry.json` (validated by `backend/app/forecast/model_registry.py`), `experiment-registry.json`, Holm family counter, `StageLeak` locks. This plan adds uniformity, not a new system.

## Registration (before any score is computed)
A `preregistration-long-vN.json` containing: question; hypothesis; falsifier; data snapshot ids (store manifest sha256 + last bar date + announcement watermark); universe; origins; horizon; target; features (versioned names, definitions, availability rule); model and frozen settings; baselines and controls; metrics; inference (conservative p, one-/two-sided); Holm family size **after** adding this study; decision rule; `registered_before` statement; hash. Amendments may only be added before outcomes of the affected test exist and must state when they were made.

## Execution
Runners read the registration, verify its hash, refuse to run on a mismatch, write results to a new run directory (never overwrite), include the registration hash and code hash in the result. A defect found after a run voids that run (kept, renamed `…-VOID-…`, with an amendment explaining) and the study is rerun; earlier unaffected results stay.

## Family and multiplicity
One global ledger of tests (`$R/v4/studies-summary.json` generalised): study, universe, signal, p, completed flag. Unfinished tests count as p=1. Holm over the whole ledger. Prospective evaluations form a **separate** family (their own pre-set count).

## Result immutability and lineage
Result JSON + report are append-only; superseding results reference the one they supersede. Model registry rows carry `weight_revision` (local training: source sha256), `evidence_label` (RETROSPECTIVE / RECONSTRUCTED_PRICE_HINDCAST / PROSPECTIVE_SHADOW) and `holdout_state`.

## Promotion and rejection
Only through `FORECAST_VALIDATION_AND_PROMOTION_STANDARD.md`. Rejection is mechanical at the first failed clause; a rejected direction is closed and not re-run with new seeds or settings.

## Reproducibility
Seeds recorded; MPS non-determinism disclosed (neural only); data snapshot hashes; code hash of `backend/app/forecast` + runner; environment versions in the result header.
