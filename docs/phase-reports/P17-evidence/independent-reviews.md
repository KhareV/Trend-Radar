# P17 independent reviews — 3 November 2026

## Completed final fallback

Model: native `tr_critical_reviewer_sol`, **gpt-6.1-sol / high**. Read-only, independent of implementation. Verdict: **PASS for local technical/synthetic-fixture source**, no open mandatory source findings. Code/runtime hash reviewed: `87ea55f372b2c1f89087be2e099206659da909029ab4e49e98b812187b1f5ffc`.

Observed independent command (repository root):

```sh
backend/.venv312/bin/python -m pytest backend/tests/test_event_study_math_p17.py backend/tests/test_event_study_context_p17.py backend/tests/test_event_study_data_p17.py backend/tests/test_event_study_recovery_p17.py backend/tests/test_lab_registry_recovery_p16.py backend/tests/test_lab_recovery_security_p16.py -q --disable-warnings
```

Observed result: **124 passed in 63.52 s, exit 0**. This is a transcription of the native reviewer tool result. The reviewer did not save raw stdout or its inline Python probe scripts. Its temporary worlds were cleaned automatically; no nonexistent log artifact is claimed. Additional permanent regression cases subsequently added to the test files can increase the count when replaying this command; application source remained unchanged.

Independent isolated probes: exact original mixed P17-research/P16-holdout leak now refuses the conflicting P16 lock before persistence; concurrent incompatible mixed admissions produce exactly one lock; identical family labels classify by canonical spec version; a selected score inconsistent with its stored trial is rejected before reservation and reproduction with zero evaluator calls; shared-event EXCLUDE participant counts and exact issuer/listing membership remain correct.

The reviewer checked manifest, trial, selection and result ownership before evaluation, shared canonical event dependence, calendar vintages, original-source rights/export binding and OOS reserved-pool concurrency. Full final backend/frontend gates remain primary responsibility and are recorded separately.

## Earlier independent specialist rounds

- P16 acceptance: native Sol High independent review PASS. Sixteen focused recovery tests and both documented 1,000-world Gaussian calibration cells reproduced. Fresh full backend 1,587 and relevant frontend gates passed before owner acceptance. P16 acceptance remains qualified; see its report and ledger.
- P17 quantitative/temporal: native `tr_quant_reviewer_sol`, gpt-6.1-sol/high, PASS after repairs. Reproduced the 4,000-world diagnostic calibration byte-for-byte; independently checked nonconstant NEXT_CLOSE CAR, split/dividend accounting, archive repack exposure, missing-feature AR denominators and estimation-calendar backfill refusal. Its final fast math/data/context run observed 54 PASS; final context refinement 11 PASS. Later Astra/fallback findings required additional repairs and the completed final fallback above supersedes those narrower earlier verdicts.
- P17 security: native `tr_security_reviewer`, gpt-6.1-sol/high, PASS after original-source export permission, full-projection digest, same-entitlement-snapshot, capacity, record binding, concurrency and context/technical isolation repairs. Final isolated probe exit 0; its then-reviewed service-file SHA256 was `bb6e54b0d7ea286691bf5d40bc734c62f74f0aaeb2935f1eb790b4736a4831de`. Later integrity/OOS changes were independently reviewed by the final fallback. An overlapping broader API/lifecycle run was interrupted (15 PASS, 1 FAIL, exit 2) during method edits and is not final PASS evidence.
- P17 UX: independent gpt-6.1-sol/high read-only review PASS after stale-result withholding, prior-exposure warnings, units, actionable source errors and failed-evaluation messaging. It reviewed a clean 24-case P17 Chrome run and one live full-stack pass, independently exercised focus trapping/restoration, revoked availability, partial missing values and chart/table equivalence, and inspected 390/768/1024/1440 result screenshots. Independent partial-state axe: zero violations. The nonblocking adjacent partial-status suggestion was implemented; final reruns include a permanent partial case.

## Authorized Astra attempt

One native `tr_critical_reviewer`, **gpt-6-astra / high**, was invoked for the focused P17 methodology review. It identified the alternate-split OOS path, calendar-vintage gaps, shared-event participant dependence and methodological qualifications. It ended at the account usage limit without a final verdict: **INCOMPLETE — NOT PASS**. The completed Sol High fallback independently reviewed the corrected source and found/repaired the additional mixed-version, semantic-binding, namespace and EXCLUDE-count issues. No second Astra review was invoked. The earlier P16 Astra/Claude Opus attempts also did not pass.

## Other actual model use

Repository primary default: `gpt-6.1-sol`, medium (`.codex/config.toml`); primary integration was performed by this Codex session. Bounded exploration used Luna. Native Sol implementation workers handled data/math (high) and frontend (medium); their self-tests are implementation evidence, not independent audits. No runtime paid-provider or model integration was activated. Human testing, actual screen-reader validation, licensed empirical research and public/production acceptance remain outside these verdicts.
