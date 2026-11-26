# Product validation

**P07 product validation status (31 Oct 2026):** Synthetic Chrome/axe checks cover four viewport widths, reduced motion, readable numeric breadth alternatives, sector table keyboard region, pinned stock navigation, and honest unavailable/offline/rights states. This is engineering evidence only. No people used the P07 dashboard in a task study and no screen-reader participant outcomes were measured; P06's five-task protocol remains `NOT_TESTED_WITH_USERS`. No market forecast usefulness claim is authorized.


**Status: NOT_TESTED_WITH_USERS.** No participant was recruited, no task time or success rate was measured, and no predictive outcome is inferred. This expands the P00 baseline into a reusable P06/P21 instrument. Use synthetic or separately rights-cleared data only. Do not collect trades, holdings, credentials, or restricted source records.

## Participants and setup

Recruit at least six India-equity research users across novice (2), intermediate (2), and experienced (2) levels, including at least two primarily keyboard users and one screen-reader user if available. Record actual composition, accessibility needs, device/browser, and viewport. Obtain consent for observation and quotes; use anonymous IDs. Provide the same frozen synthetic fixture and five tasks in randomized peer order, with no coaching beyond the standard introduction. Allow 20–30 minutes per participant plus a five-minute debrief.

## Task script

Tell participants: “This interface uses synthetic example data. Scores describe a method, not a forecast or recommendation. Please think aloud and say when evidence is missing or a term is unclear.” Start at Market/home.

1. **Locate:** Find an eligible listing in Discover and open its stock evidence. Identify generation coverage, market session, and method.
2. **Explain rank:** Identify the composite score and one supporting factor. Explain what the score represents and whether it establishes future performance.
3. **Find uncertainty:** Point to unavailable, stale, or failed evidence. Explain whether it is zero, negative, unknown, or rights blocked.
4. **Compare:** Compare two listings with the metric table or chart values. Explain a date-alignment or missing-data caveat.
5. **Save:** Save a listing to Watch, reopen it, and explain what happens if current data is missing or rights are blocked.

Keyboard participants use keyboard only. Record whether sort, filter, chart table, compare, watch, modal search, and retry are reachable, operated with Enter/Space where appropriate, visibly focused, and announced intelligibly. At 390px repeat task 1 and primary actions from tasks 4–5; check 200% zoom. Screen-reader participants use their preferred assistive technology.

## Recording sheet (one row per participant and task)

| Field | Record |
|---|---|
| Anonymous ID, task, viewport, input method | e.g. P01, Locate, 390px, keyboard |
| Time | Start/end and elapsed seconds from instruction to declared completion |
| Outcome | Complete unaided / complete with prompt / incomplete, with reason |
| Navigation or interaction errors | Count wrong routes, dead ends, hidden controls, focus loss, unintended actions |
| Source/coverage/method understanding | Correct / partial / incorrect, with explanation |
| Uncertainty understanding | Distinguishes zero/negative from unknown/stale/partial/rights denied: yes / partial / no |
| Confusion and quotation | Brief observation; verbatim quote only with consent |
| Moderator notes | Prompts, interruptions, environment issues, defect references |

Report unaided completion rate with denominator, median duration for completed tasks, errors per task, and source/uncertainty interpretation rate. Segment by keyboard, screen reader, and mobile experience. Small samples are diagnostic, not population estimates. P21 should repeat the same script and fixture and report differences with denominators and participant composition.

## Current gate

Automated synthetic Playwright/axe checks establish implementation behavior only. Human task outcomes, qualitative confusion, and assistive-technology usability remain **NOT_TESTED_WITH_USERS** until consented participants complete this sheet. Any technical fixture-scope acceptance must retain that limitation.

## P16 laboratory verification (3 Nov 2026)
Synthetic technical verification:142 frontend unit tests;54 lab Chrome cases and1 live backend/browser case, including keyboard/dialog/focus, axe, dark-only presentation,390/768/1024/1440 widths, complete chart tables, undefined values, rights/offline/invalidated states and inference-domain disclosure. Independent final UX verdict PASS. This is not human outcome validation: P06 remains NOT_TESTED_WITH_USERS, screen-reader/real-device human study NOT_RUN. No strategy performance or predictive result is validated. See [P16](phase-reports/P16.md).


## 3 November 2026 — P17 technical checkpoint

P17 browser/axe/keyboard and responsive fixture checks are engineering verification, not validation with users or assistive-technology users. Synthetic AR/CAR and contextual MSE examples are not licensed real-market or investment-performance evidence. Human testing remains NOT_TESTED_WITH_USERS; actual screen-reader/real zoom and empirical validation must not be inferred from automated accessibility checks.


## 4 November 2026 — P17 final technical gate

Independent P17 UX and 25-case Chrome/live checks passed, including responsive widths390/768/1024/1440, focus, actual rights/error states and undefined partial values. Dark presentation only was checked. Human/screen-reader/real-zoom/light-theme outcomes remain NOT_RUN; no real-market, causal or predictive validation follows from these tests.

## 4 November 2026 — P18 technical checkpoint

P18's browser, axe, keyboard and responsive checks are engineering verification. They are not validation with users, analysts or assistive-technology users (NOT_TESTED_WITH_USERS / NOT_RUN). Whether people read experimental candidate output as a ranking is untested; the design (permanent banner, listing-id ordering, BLOCKED promotion) is a mitigation, not evidence.


## 4 November 2026 — P18 owner-acceptance policy

P18 engineering gates now include54 Chrome cases with keyboard/axe/reflow390/768/1024/1440 and1 real FastAPI/browser lifecycle;166 unit tests. These are synthetic engineering evidence, not analyst/human validation. NOT_TESTED_WITH_USERS, screen reader/real zoom NOT_RUN. Explicit controlled-domain request and provenance are mitigations against misreading synthetic association, not proof of user comprehension.

Evidence: [P18 current acceptance](phase-reports/P18.md#10-final-owner-acceptance-audit-and-defensible-fail-closed-disposition), [receipt](phase-reports/P18-evidence/owner-acceptance-20261104.json).


## P19 governed copilot — implementation checkpoint, 4 November 2026

P19 is an optional inspect-plan-then-retrieve research workflow for Discover, Investigate, Explain and (when separately available) Monitor. Fixtures can verify task mechanics, truthful unavailable/partial/rights/provider/budget states, citation navigation, keyboard/axe and responsive layouts. They do not establish human usability, investment usefulness, real-source accuracy or predictive performance. Human outcomes remain NOT_TESTED_WITH_USERS; no external AI or public product has been activated.

## P19 corrected implementation policy — 5 November 2026

Ask TrendRadar is optional synthetic/mock research assistance with an inspectable plan before bounded read-only execution, four modes, evidence citations/counterevidence, visible provenance/coverage and provider/privacy/budget states. Monitor explains existing fixture alerts or drafts a hypothesis only; it never activates or sends. NO_AI/feature-off leave the deterministic workstation usable. Automated browser/keyboard/axe checks and static UX review do not establish human usefulness, regulatory suitability, market prediction or real-data validity. Human outcomes remain NOT_TESTED_WITH_USERS; public/production gates remain closed. [P19](phase-reports/P19.md).


## P20 operational hardening — 6 November 2026

P20 fixture validation separates infrastructure status from predictive value. The `/ops` UI states local operational health and does not label it v1 market data. Null/unmeasured coverage/latency and unavailable evidence remain explicit. Synthetic601-listing browser measurements and four-width axe/keyboard checks do not replace user research, field INP or production performance validation. No investment-performance claim follows from operational tests. P06 human outcomes and P21 release gates remain separate.


---

## P21 final representative task study — HUMAN_USER_VALIDATION: NOT_RUN (9 November 2026)

The complete instrument is prepared in [`user-study/`](user-study/README.md): protocol, eligibility and roles, consent script, recruitment screener, twelve task scenarios with scorer answer keys (first use, discovery, score meaning without false confidence, missingness, warning comprehension, comparison alignment, evidence provenance, rights comprehension, offline/stale interpretation, synthetic replay, experimental result, watchlist and keyboard-only operation), recording sheet, fixed analysis plan, and `tools/p21_study_analyze.py`. **No participant exists, so no completion rate, time, error rate, comprehension rate, confidence or accessibility finding is reported. There is no P00/P06 baseline** (those phases recorded none), so no improvement can be claimed. The analysis tool counts only rows typed `HUMAN` with a consent ID and rejects personas, automated runs and AI-simulated users.

**What was done instead (engineering evidence, not user research):** eleven real-route journeys × four widths (390/768/1024/1440) on the live synthetic stack, each with automated axe, keyboard reachability and visible-focus checks, overflow checks, no failed API calls, no unintended write, no non-loopback request and no console error; offline/outage honesty (cold `NO_DATA`, warm labelled "not current"); no-AI operation. These establish behaviour, not comprehension or usability for people; screen-reader (VoiceOver/NVDA/JAWS), real zoom/magnification and light-theme validation remain **NOT_RUN / NOT_TESTED_WITH_USERS**.

**Stop-ship signals the study must watch** (any single occurrence): a score read as a prediction or recommendation; a stand-in or missing value read as an observation; synthetic output read as real-market evidence; a figure whose source or clock cannot be found; a primary task not operable by keyboard. Owner decisions before any session: D-06 (counsel-approved consent/notice wording), D-07 (recruitment and incentives).
