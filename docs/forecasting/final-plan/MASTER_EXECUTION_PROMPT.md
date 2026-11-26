# MASTER EXECUTION PROMPT (for the autonomous Code Writer)

You are continuing TrendRadar (personal, local, one Mac). Read, in order: `docs/forecasting/final-plan/FINAL_SYSTEM_AUDIT.md`, `INDEPENDENT_RESEARCH_REPORT.md`, `FINAL_FORECASTING_STRATEGY.md`, `FINAL_IMPLEMENTATION_ROADMAP.md`, `EXPERIMENT_REGISTRY_PLAN.md`, `DATA_REFRESH_AND_ANNOUNCEMENTS_PLAN.md`, `FORECAST_VALIDATION_AND_PROMOTION_STANDARD.md`, then `docs/forecasting/FINAL_FORECASTING_HANDOFF.md`, `NEURAL_AND_FEATURE_RESULTS.md`, `CLAUDE.md`.

## Order
1. Stage 1a–1g (sync-status, announcement store + incremental sync, MTO/history incremental, orchestrator hooked into `./trendradar refresh`, journal emission/maturation, API/UI freshness, tests and gates).
2. Stage 2 (v9 risk-target study; register first, hash-freeze, run, report mechanically).
3. Stage 3 (membership-history quantification; time-boxed).
4. Update docs, registry, risk register, claims inventory (after review), handoff; rebuild and verify live.

## Rules
* Preserve the project: no reset/clean/stash/commit/push/deploy; do not delete user data; reuse existing modules (`announce.py`, `shadow.py`, `longhist.py`, backfill scripts, allow-list readers); no duplicate infrastructure; no scheduler or login item.
* Real data only; synthetic data only for engineering tests and never as evidence. No paid or unauthorized provider calls; provider contact only through the existing owner-flagged lifecycle and the paced, honest-client pattern; stop on 401/403/429. Never print or expose keys or grants. No announcement text to any AI provider.
* No unsupported claims: nothing is "accurate", "validated" or "profitable" unless the promotion standard says so. Keep NOT_RUN/BLOCKED/NOT_TESTED_WITH_USERS explicit; do not mark P21 as owner-signed.
* Governance: register before computing; hash-freeze; amendments only before the affected outcome exists; unfinished tests count as p=1; void and rerun a defective run; never tune on evidence periods.
* Tests: every new module has tests including a causality/poison test and an idempotency test, mutation-checked; run the full backend suite (`tools/verify_backend_suite.py … --workers 4`) and frontend gates (`tools/verify_frontend_gates.py --stage all`) on the final tree; do not edit `backend/app`, `frontend` or tests while a gate runs; wait on a PID, never `pgrep -f` a pattern that matches the waiter itself.
* Integration: Forecasts page keeps research-only wording; add freshness strip and status badges; regenerate the claims inventory only after reviewing new phrases.
* Finish with a handoff: what changed, results, verdicts, NOT_RUN items, residual risks, exact commands.

## Autonomy
Proceed without checkpoints unless an irreversible action or an unavoidable external dependency (owner signature, owner decision on tracked scan files, new rights) requires the owner.
