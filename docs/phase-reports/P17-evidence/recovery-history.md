# P17 — Event studies and contextual/quant evaluation

Status: **IN_PROGRESS**. Recovery checkpoint, 3 November 2026. P16 is OWNER_ACCEPTED for its qualified technical/synthetic-fixture scope; P17 alone is authorized. STOP before P18. No P17 acceptance or final audit PASS is claimed at this checkpoint.

The canonical v2.1 prompt SHA256 is `532fd804e016680f9374759aa9f2c1ed7287ba7b5b4ab768ba91cb5d189cf074`; canonical manifest SHA256 is `e80bf43dcc2e67df7a7dd6258a8a0e0284e6331f2d33caf7794291ed60ad9d5f`. HEAD is `3978dbb79118e08760a55ebfcd6629fb3af69bbb`. All preexisting uncommitted work is preserved.

## Implemented work under verification

A. Versioned event cohorts project actual P11 IDs, original claims and rights-checked passages into the existing P15 immutable archive. Every archived evidence record is rebound to the current original P11 projection; fabricated archive content is refused. Current corrections, withdrawals, retention and rights changes invalidate prior studies. GLOBAL policy/macro records preserve empty issuer identity and cannot become company observations.

B. Explicit archived exchange sessions align information availability to the next eligible open or close. Information time conservatively includes publication, retrieval, first-seen, ingestion and claim availability. Missing dissemination remains visible; verified original public retrieval is a conservative availability bound, not a claim of earliest public dissemination. Uncertain publication times cannot support inference. No weekday calendar is fabricated.

C. Market-adjusted, intercept-plus-beta market-model and eligible PIT sector-adjusted arithmetic abnormal returns are implemented. CAR is a sum of residuals in return fractions. RAW prices reconstruct split/dividend total returns; later outcomes are separate from estimation inputs. NEXT_OPEN descriptive event returns include the overnight gap (previous close to first tradable close); they are not executable portfolio returns. NEXT_CLOSE shifts to the next close interval. OLS estimation precedes both information time and negative event-window start, separated by the registered gap. Missing data, unsupported corporate actions and zero benchmark variance block the affected result.

D. Concurrent issuer events, connected overlapping windows, repeated issuers, date concentration, authorized GLOBAL macro/policy events, PIT sector concentration and prior volatility diagnostics are explicit. LABEL and EXCLUDE policies preserve exclusion counts. Missing confounder coverage cannot establish absence of confounding. Association never establishes causality.

E. The existing P16 registry, hash chain, locks, chronological splits, purging, embargo, failed-attempt history and durable held-out exposure ledger govern studies. Technical-only and context-added train-only OLS compare identical realized CAR rows, with pre-outcome technical matching, context ablation and descriptive permuted-label controls. Incremental MSE significance is UNVERIFIED; p-values and intervals are withheld. Full candidate history is retained; no context changes frozen legacy scoring or production rankings.

F. Default-denied typed APIs and a flagged event-studies UI use JSON captured from the real backend/P11 fixture. Configuration, evidence, alignment, AR/CAR, exclusions, confounders, manifests, comparisons, controls, uncertainty, rights and unavailable states are integrated. Frontend and live-browser verification remains in progress.

## Statistical and rights policy

P16's inference default remains UNVERIFIED. Assertions of synthetic Gaussian batch assumptions cannot override uncertain public time, confounding, inadequate clusters or unavailable historical coverage. CAR inference never establishes incremental MSE inference. Row permutation controls are descriptive diagnostics and do not provide a dependence-aware null test. No empirical alpha, causal effect, investment performance, strategy superiority or predictive value is validated.

Real licensed historical sources remain blocked by RB-P15-01. Public/production/authentication, actual human/screen-reader testing and predictive gates remain closed. The API requires the explicit synthetic fixture flags; all providers, schedulers, scans, external notifications and trading remain disabled. Export additionally requires current original-source TEXT and META redistribution permission before and after serialization, as well as archive redistribution rights. Optional context archive kinds are isolated from the P15/P16 technical-only view.

## Verification checkpoint

Data/math tests: `backend/.venv312/bin/python -m pytest backend/tests/test_event_study_math_p17.py backend/tests/test_event_study_data_p17.py -q` — **43 PASS**. Full final gates and independent security, quantitative and UX verdicts are pending; no final-tree completion claim is made.

P16 acceptance evidence is in `P16-evidence/owner-acceptance-20261103.json`. Its prior Astra attempt was incomplete; independent Sol High fallback passed. P17 Astra has not been invoked at this checkpoint.

## Recovery and rollback

Use only disposable archive/laboratory/context databases and synthetic sources. Existing P15 catalogue recovery and P16 registry upgrade/rollback remain authoritative; no duplicate database or identity registry is introduced. Turn off `TR_EVENT_STUDIES_FIXTURE_MODE` and `NEXT_PUBLIC_TR_V2_EVENT_STUDIES` to close P17 routes. Do not roll back accepted P15 publication logic. Adding any application code changes the shared P16 code hash and correctly invalidates experiments locked under an older method tree; create a newly registered experiment rather than bypassing that check.

## Repair ledger (still under final verification)

- Independent security review identified that archive redistribution did not authorize original-text export. Added independent current P11 TEXT/META redistribution checks on both sides of serialization. Display/history rights alone remain insufficient.
- Archived event content is now compared field by field with the current rights-checked P11 projection, excluding only projection receipt and storage key. Hash-valid fabricated content is rejected.
- The shared P16 service now rejects P17 experiment IDs at every public lifecycle boundary instead of misinterpreting a different manifest shape.
- A 1000-study capacity limit is admitted atomically under the existing registry process/file lock. Existing identical registrations remain idempotent; no list is silently truncated.
- Optional EVENT_EVIDENCE and PIT_SECTOR_MEMBERSHIP archive kinds are explicitly opted into by P17 and excluded from default P15/P16 views. Context denial/rollback cannot invalidate technical-only inputs.
- Control matching excludes only announcements already known at the decision time; future announcements cannot select a convenient control.
- P17 event uncertainty is always UNVERIFIED pending a separately defended estimator/calibration. P16's conditional synthetic policy remains unchanged. Neither user assertion of a synthetic domain nor positive CAR releases unsupported inference.
- Taxonomy/rule versions and occurrence/effective/correction clocks survive into cohort evidence.

Initial lifecycle regression run: 5 PASS / 3 FAIL. One failure exposed the P16/P17 type-boundary defect; one was a test assertion using a nonexistent inference field; one exposed scrubbing of precise invalidation reasons. Repairs and corrected assertions are under rerun. Initial API negatives 12 PASS; context diagnostics 5 PASS; combined data/math/API/context 60 PASS. These are intermediate counts, not final gate totals.

Explicit release blocker **RB-P17-01**: P17 has no authenticated principal or tenant isolation. Local feature flags are not authentication. Public/authenticated or production activation requires a separately approved access-control design and source permissions.

Further adversarial export review found a HIGH vacuous/subset-allow race: an empty or partially revoked current source projection could satisfy redistribution checks after the previous validity check. The export gate now binds the same current projection to the entire locked source digest; empty/subset/changed-document projections refuse export. The independent reviewer reproduced these refusals with otherwise explicit TEXT/META redistribution grants. A final same-entitlement-snapshot refinement remains under integration, so security PASS is not yet claimed.

Repaired lifecycle subset: 8 PASS (226.94 s; before the latest export signature change). Full backend run started as an exploratory integration run and overlapped source repairs; any failures in it require clean final-tree reproduction. It is not final evidence.

## Adversarial methodology review and final fallback

The one authorized P17 Astra review found additional mandatory defects but ended at its usage limit before returning a verdict. **Astra is INCOMPLETE, not PASS.** Its findings were repaired: calendar-vintage checks for prior volatility and actual tradable anchors; incompatible alternate-split research/OOS reservations; multi-participant event identity, dependence and exports; exact observation pruning after EXCLUDE. Methodological qualifications also now explain cross-target raw delta-MSE selection and retrospective EXCLUDE cohorts.

A genuinely independent Sol High fallback then demonstrated a new mixed-version integration regression: P17 research outputs could enter a newly locked P16 test through a different split. Conditional P16/P17 reservation guards now refuse incompatible admission under the existing process/file lock, guard search and trial reproduction, and prevent reused cross-phase test consumption. P16-only behavior is preserved. A P16 family label beginning `p17:` remains a P16 experiment; canonical spec_version controls adapters, lists, counts and capacity. Additional manifest/trial/selection/result ownership checks reject semantic substitution before evaluation or durable test consumption.

The completed independent fallback returned **PASS** for source at code/runtime hash `87ea55f372b2c1f89087be2e099206659da909029ab4e49e98b812187b1f5ffc`. It ran **124 tests (63.52 s)** plus independent mixed-version, concurrent admission, namespace, selection-binding and participant-count probes. No mandatory source finding remained open. This is a Sol High fallback verdict, not an Astra verdict. Clean complete regression gates remain in progress.

The earlier clean quantitative review passed its qualified scope, reproduced 4,000 controlled worlds byte-for-byte and independently checked split/dividend and nonconstant NEXT_CLOSE goldens. Earlier security review verified source text redistribution, full-projection export binding, concurrency, capacity and technical/context isolation; the fallback rechecked subsequent integrity changes. Independent UX review passed after actual browser checks, source repairs and a clean 24-case browser/one-live run; the final rerun additionally includes a permanent partial-result case and adjacent coverage warning.
