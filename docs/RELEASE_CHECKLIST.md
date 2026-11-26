# Release checklist (future, not executed)

**P12 extension (not approved for release):** Include `/api/v2/issuers/{issuer_id}/research` in RB-P10-01/RB-P11-01 authentication and audience-entitlement work. Before any public or real-source use, obtain source-specific display/excerpt/derived/calculation/retention rights, an authenticated user and rate limit, secure network/provider configuration, production migration review, long-document content controls, real-source numerical and entity validation, real screen-reader/device testing and owner release approval. `TR_CONTEXT_FIXTURE_MODE` plus `TR_SERVING_FIXTURE_MODE` and `NEXT_PUBLIC_TR_V2_RESEARCH` are synthetic test switches, not a release authorization. No production migration or publication was run.

**P08 checkpoint (1 Nov 2026):** Local fixture screener and saved definitions are technical evidence only. Before real/public release, obtain rights for each underlying source and derived field, prove deployed revocation and cache behavior, validate historical run selection if introduced, complete human accessibility/privacy review and obtain explicit owner release approval. No production migration, scan, public export or deployment occurred. See [P08](phase-reports/P08.md).


**P07 checkpoint (31 Oct 2026):** The synthetic analytics route and dashboard are local technical evidence only. Before real/public activation, obtain source/use-specific index, classification, calendar, constituent and derived-display/export rights; verify official sessions and classification continuity; rehearse private generation rollback and browser revocation in the deployment environment; complete human accessibility/product study and explicit owner release approval. P13 macro/context is not connected. No P07 migration, scan, public export or deployment occurred.


**P06 checkpoint (31 Oct 2026):** Synthetic browser/axe coverage and a human-task instrument do not establish a production accessibility or usability release gate. Recruit consented users, test assistive technology and the deployed environment, complete rights/legal approval and all phase gates before release. No publication or deployment occurred in P06.

**P05 checkpoint (31 Oct 2026):** Synthetic fixture serving and private static verification pass local tests; no release gate is thereby satisfied for licensed/public data. Before release, obtain and record per-field source rights, audit existing public snapshot assets, rehearse production generation migration and restore, verify persistent revocation under real browser/storage policies, perform full accessibility and deployment-environment browser tests, and obtain explicit owner deployment approval. No deployment, public snapshot change or production scan occurred in P05.

Core requires accepted P00–P14 and P20–P21; P15–P19 separately disabled/blocked/experimental unless accepted. Full research requires entitled PIT corpus and accepted P15–P18. AI-enabled requires P19 provider, privacy, rights and budget approval. Gate on zero mixed generation, complete member disposition, manifest checksum, fallback correctness, legal/rights review, authenticated mutations, restore drill, reproducible tests, browser/a11y task results, privacy controls, rollback and explicit operator approval. No release action occurred in P00. See [Progress](IMPLEMENTATION_PROGRESS.md) and [Regulatory](REGULATORY_AND_PRIVACY_READINESS.md).

## RELEASE BLOCKERS (explicit, recorded 1 Nov 2026)

**RB-P09-01 (risk R-P09-01) — BLOCKS ANY PUBLIC OR UNTRUSTED-NETWORK EXPOSURE of `GET /api/v2/stocks/{listing_id}/evidence` and `GET /api/v2/compare`.** Each request verifies the whole pinned generation (about 1.2 ms per listing per read, more with long charts; a baseline request reads two generations) on a synchronous worker, so repeated calls are a CPU amplifier. Before these routes are reachable by anyone other than the operator, **all** of the following must exist and be verified: (a) per-client rate limiting and a global concurrency cap in front of or inside the service, (b) authenticated access or an equivalent network restriction, (c) a parsed-generation cache keyed by (run, manifest digest) or an equivalent measured bound, (d) a load test at the real universe size with 5,000-bar charts, (e) owner approval. The routes are fixture-only and default-deny (`TR_SERVING_FIXTURE_MODE`), so none of this is active today; accepting P09 for its technical scope does **not** clear this blocker. The same blocker applies to P10's source-health and document routes once they exist.

**RB-P10-01 (risk R-P10-01) — BLOCKS ANY PUBLIC OR UNTRUSTED-NETWORK EXPOSURE of `GET /api/v2/context/sources` and `GET /api/v2/context/documents`, and of any future document text or excerpt.** The endpoints have no authenticated principal. Before release: add authentication, decide display versus public-snapshot versus redistribution per audience with the P01 registry, and obtain written rights for every real source. All seven real candidates are `RIGHTS_BLOCKED`; no real-provider request has ever been made.

**RB-P11-01 (risk R-P11-01) — extends RB-P10-01 to `GET /api/v2/finance/facts`, `/finance/facts/{id}/revisions`, `/finance/ratios`, `/api/v2/context/events` and `/context/events/{id}`.** These return derived figures, claims and short evidence passages of licensed text. Before any public or untrusted-network exposure: authentication and an audience decision (display vs public snapshot vs redistribution) per source via the P01 registry, written rights for every real source (all are `RIGHTS_BLOCKED`), and a reviewed real-document extractor. Nothing in P11 weakens RB-P10-01 or adds a write path.

**RB-P13-01 (risk RB-P13-01):** before any exposure of `/api/v2/relationships/*` or `/relationships`: authentication and an audience decision per source, written rights for every real macro/filing source (all `RIGHTS_BLOCKED`), a real sector classification feed, counsel review of derived-relationship display, a structured claim polarity field, and a live full-stack browser test. P13 adds no write path and no outbound request.

**RB-P14-01 / RB-P14-02:** before any exposure of the monitor: authentication and audience decision, rate limiting per client, counsel review of consent wording and Indian privacy obligations, a real delivery provider with credentials isolation and written rights for EXTERNAL_ALERT on every source, scheduled-evaluation design, and a fresh independent security review. P14 adds no scheduler and no outbound network client.

**RB-P15-01:** before any real use of the replay: a licensed historical source with proof of inactive/delisted coverage, a real exchange calendar, authenticated access and an audience model, rate limiting and an archive-load cache, a measured storage format decision (Parquet vs NDJSON), counsel review of redistribution and data-protection duties, a fresh independent adversarial review, and an explicit owner decision that "permitted by rights" may be shown at all. P15 adds no scheduler, no provider client and no outbound network call.

**RB-P16-01:** the laboratory remains fixture-only; see the current P16 recovery gate below.

## P16 recovery gate (3 Nov 2026)
P16 technical acceptance is separate from real/public/production release. Require owner P16 acceptance, licensed PIT constituents/calendar/prices/actions and explicit backtest/derived-display/export permissions, verified current cost assumptions, PIT sector classification if claimed, legal review, authenticated protected deployment, capacity/storage controls, backup/restore of private DB+trusted checkpoint, and owner deployment approval. No calibrated generic finitevariance or rare-loss inference is claimed; default UNVERIFIED remains enforced. No real trades, notifications, providers, scans/schedulers, AI, or automatic model promotion. [P16](phase-reports/P16.md).


## 3 November 2026 — P17 technical checkpoint

P17 technical fixture verification does not authorize real event ingestion, historical data licensing, public/authenticated API exposure, static publication, production migration/deployment, automated scans/schedulers, AI processing, notifications, orders or performance claims. Required external gates include licensed historical market/context data, per-use source grants, access-control design (RB-P17-01), legal/regulatory/privacy reassessment and actual human usability testing. P18 remains NOT_STARTED until separate owner authorization after P17 acceptance.


## 4 November 2026 — P17 final technical gate

P17 is AWAITING_OWNER_ACCEPTANCE, not approved for release. P18 is NOT_STARTED. Close P17 flags and rebuild default before any separately approved rollback/deployment; preserve archive, registry, checkpoints and exposure history. Full final local synthetic gates do not authorize public/authenticated exposure, real sources, production actions or forecasting claims.

## 4 November 2026 — P18 technical checkpoint

P18 does not authorise: promotion of any candidate, blending into scores/screeners, exposure of `/api/v2/candidates` beyond local fixtures, real or licensed historical research, event/relationship-conditioned models on real data, shadow monitoring of live scans, or any predictive/profit claim. Before any release: authentication and tenant isolation (RB-P18-01), licensed point-in-time history (RB-P15-01), owner approval, empirical validation on licensed data, licensing and business/regulatory review, human and assistive-technology validation. Rollback: unset `TR_CANDIDATE_MODELS_FIXTURE_MODE` and `NEXT_PUBLIC_TR_V2_CANDIDATES`, or set `TR_CANDIDATE_MODELS_KILL=1`; keep registry, ops DB, checkpoint and lock files together.


## 4 November 2026 — P18 owner-acceptance policy

P18 OWNER_ACCEPTED for verified synthetic mechanics; P19 alone next, STOP before P20. Never promote candidates or expose unauthenticated local-fixture routes. Default unknown directional domains block admission. Rollback closes candidate flags/global kill and preserves registry/archive/ops DB+checkpoint+lock; do not reset test reservations or rehash v1 timestamps. Real/public/production/AI-processing, authentication, licensing, human and empirical gates remain closed.

Evidence: [P18 current acceptance](phase-reports/P18.md#10-final-owner-acceptance-audit-and-defensible-fail-closed-disposition), [receipt](phase-reports/P18-evidence/owner-acceptance-20261104.json).


## P19 governed copilot — implementation checkpoint, 4 November 2026

P19 is default OFF and not released. Both frontend root/assistant flags are required for /ask and its API proxy; backend independently requires AI_ENABLED plus explicit fixture mode. Any later external activation requires signed owner deployment approval, per-source AI rights, credential management, privacy/jurisdiction and budget review, and an off switch. No source data, analyst context or secret may reach a third party under this phase. No-AI deterministic pages remain usable. Final synthetic/mock acceptance is separate from production/authentication/human/real-data approval. P20 remains NOT_STARTED and unauthorized.

## P19 corrected implementation policy — 5 November 2026

P19 remains unavailable for public/production release regardless synthetic verification. Require separate owner acceptance, authentication/tenant isolation, source rights/AI-processing permission, implemented signed provider activation, credentials/privacy/jurisdiction/budget, production deployment/migration and human validation. Feature flag off denies UI and active backend/proxy path; rollback disables AI/UI, clears only disposable sessions/caches under retention policy, preserves append-only usage and all source stores/research locks. No commit/push/deploy/provider activation/real scan/notification/trade occurred. Existing16 moderate development-tool advisory item remains open; current production0 does not make full inventory clean. [P19](phase-reports/P19.md).


## P20 operational hardening — 6 November 2026

P20 is not a release authorization. Require final-tree ledger, scoped completed independent security/integrity/UX reviews, verified recovery/outage drills, zero mixed-generation stress, optional-disabled startup, real browser/axe/performance and dependency checks. Hosted CI remains NOT_RUN unless actually executed. Keep external-provider switches off even when credentials exist. Require trusted production identity, tenant isolation, source/redistribution/AI rights, privacy/legal/security and real-provider reviews, human validation and explicit P21 authorization separately. No fixture capability, local host restriction or passing synthetic test satisfies those gates. Stop before P21.

**P20 status for P21 (8 Nov 2026):** P20 is AWAITING_OWNER_ACCEPTANCE for the local technical/synthetic scope; it is not a release authorization. Hosted CI is NOT_RUN. The disposable fixture capability, loopback listener and feature flags are not production authentication. Residuals R-P20-01…09 are open release inputs. P21 is NOT_STARTED and requires the owner's separate instruction.

**P20 closure status for P21 (9 Nov 2026):** wall-clock dependence closed for all simulable paths (see the closure report); recommendation to the owner is ACCEPT for the technical/synthetic scope. Open release inputs: R-P20-01…12 (including product defect R-P20-10 in the legacy search palette). A production release additionally needs the usual closed gates (authentication/tenancy, licensed data, providers, external AI, legal/privacy, deployment, human validation); hosted CI is NOT_RUN. Remaining fixtures dated 2026-11-10/11/12 are ingested on the fixture timeline or built relative to their world's present; the one live world that still ingests a fixed 2026-11-12 item (assistant) does not use catalyst lifecycle in its tools, but that path could not be re-run at a later date (R-P20-11).

**P20 acceptance status for P21 (9 Nov 2026):** P20 is OWNER_ACCEPTED for the technical/synthetic-fixture scope (receipt `docs/phase-reports/P20-evidence/owner-acceptance-20261109.json`). This is not a release authorization. P21 must still treat as open inputs: R-P20-01…09, R-P20-11…15 (R-P20-13 is a modal/accessibility defect in the legacy search overlay that a public release should fix first), the 8 npm development-tool findings, hosted CI NOT_RUN, and every closed gate: production authentication and tenant isolation, licensed historical data, real providers, external AI, legal/privacy approval, deployment, human usability and screen-reader validation, real-market predictive claims.


---

# P21 final release checklist (9 November 2026) — status per item; nothing is a release authorisation

Legend: ✅ done and evidenced · ⏳ prepared, awaiting an external party · ⛔ blocked / not available · ❌ NOT_RUN.

| Item | Status | Evidence / blocker |
|---|---|---|
| Release-candidate tooling: identity, manifest, gate evaluation, preflight | ⏳ implemented and unit/mutation-tested; **the final candidate has not yet been frozen, reproduced or evaluated** | `docs/phase-reports/P21.md` (written after the freeze) |
| Tier contracts: forged / stale / expired / fixture / escalation fail closed | ⏳ tested in the release suites against fixture worlds; the real candidate's evaluation is pending | `backend/tests/test_release_*_p21.py` |
| Eleven journeys × four widths (+ 320 px reflow), keyboard + axe | ⏳ run on the live synthetic stack during development; the final-candidate run is pending | `frontend/tests/v2-journeys-live` |
| Scientific-integrity re-check | ⏳ targeted suites pass; final-candidate full run pending | `tests/test_scientific_integrity_p21.py` |
| Rights matrix (0/91 real context-source cells allowed) | ✅ generated from the evaluator — **but real market data is tracked in the repository (R-P21-20)** | `P21-evidence/rights-matrix.md` |
| Recovery / rollback / revocation drills | ⏳ pending on the final candidate | `tools/run_p21_drills.py` |
| Independent reviews (security, quantitative, UX, test, one Opus) | ⏳ two rounds run; findings repaired; **no final-candidate re-review has been completed** | `P21-evidence/reviews/` |
| Hosted CI | ❌ NOT_RUN | external attestation gate; no hosted run has ever existed |
| P21 owner acceptance (signed, for the digest and manifest) | ⏳ | gate `CORE.PHASE.P21` |
| Owner ratification of P00–P15 records | ⏳ | no machine receipts |
| Real source licences, per use | ⛔ | 0 of 91 context-source cells; counsel C-06/C-07 |
| **Unlicensed real data in the repository and served by default** | ⛔ **BLOCKER** | `frontend/public/data` — 503 files, 49 MB, in `origin/main`; owner decision D-13 |
| Production authentication and tenant isolation | ⛔ | v2 API is loopback-only by design; none implemented |
| Counsel: regulatory classification; privacy/DPDP assessment | ⏳ | checklist C-01..C-15 |
| Deployment target, accounts, operators, monitoring, on-call | ⛔ | none exist |
| Human task study; assistive-technology validation | ❌ NOT_RUN | protocol ready |
| FULL_RESEARCH: licensed PIT data, independent empirical validation | ⛔ | synthetic only |
| AI_ENABLED: provider, per-source AI rights, privacy review, budget | ⛔ | none |
| Public release | ⛔ NOT AUTHORISED | needs every CORE gate with signed approvals |

**CORE is not eligible to ship**, FULL_RESEARCH and AI_ENABLED are not eligible, and none is "publicly shipped".
