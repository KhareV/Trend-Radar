# P18 independent reviews — 4 November 2026

All reviewers were Claude Code subagents run read-only against the working tree. Configured models come from `.claude/agents/*.md` (`tr-quant-auditor`, `tr-security-auditor`, `tr-ux-auditor`: Sonnet) and were not independently observable at runtime. The single optional Opus review used the Agent tool's `model: opus` override on `tr-quant-auditor`; the reviewer self-reported **Claude Opus 5.5 (claude-opus-5-5)** and that its review COMPLETED. No interrupted review is recorded as a PASS. Implementation workers (Sonnet `tr-implementer`: synthetic world builder, frontend) are implementation evidence, not audits. The primary session (Claude Sonnet 5.5) wrote the backend engine.

## P17 owner gate (before P18 implementation)

| Round | Reviewer | Result | Disposition |
| --- | --- | --- | --- |
| 1 quant | `tr-quant-auditor` | 1 mandatory defect | Syndicated duplicate representative chosen after the EXCLUDE confounder filter (a clean later copy replaced a confounded first report). Repaired (cohort filter → dedup → confounder policy). |
| 1 security | `tr-security-auditor` | PASS with defense-in-depth gap | TEST not bound to SELECTION (result substitution by a store writer); CSV numeric cells became text. Repaired (selection hash, trial id, segment, prior-exposure list; typed reproduce errors; numeric-safe `_cell`). |
| 2 delta | `tr-quant-auditor` | repairs 2, 3 PASS; repair 1 incomplete | A story's own copies counted as its confounders; textual symbol-change terms crashed; over-wide non-session action refusal. Repaired. |
| 3 recheck | `tr-quant-auditor` | 2 further defects | The narrowed refusal let RIGHTS/MERGER through; participants of one multi-issuer event flagged each other. Repaired; 16 regressions in `test_event_study_acceptance_p17.py`. |

Final state: all 45 recorded P17 implementation hashes matched at the start; backend 1700 on the unmodified tree, 1708 after the repairs; P17 Chrome 25, live 1. P17 recorded OWNER_ACCEPTED for the verified technical/synthetic-fixture scope. The prior Codex Sol High verdicts remain as recorded; Astra remains INCOMPLETE, never PASS.

## P18

| Round | Reviewer | Verdict | Findings → disposition |
| --- | --- | --- | --- |
| Quant/leakage | `tr-quant-auditor` | FAIL | D1 persistent factors + persistent listing effects: up to 29% false adoption in an extreme null; D2 CROSS_SECTION_ONLY sector confound (67%); D3 shadow stalled after 24 generations; D4 non-consecutive recovery counted; D5 method text mismatch; D6 per-candidate event lookback ignored; D7 PSI false breaches. → persistence-aware gating time-shift, calibrated cells, pagination, consecutive recovery, text, per-lookback flags, PSI floor/shares. |
| Security/registry | `tr-security-auditor` | FAIL | Shadow had no post-compute rights gate; model views leaked after revocation; ops log forked across processes and had a weak anchor/schema check; mixed-archive rights gate; lenient register parser; artifact–trial binding; two failing tests. → all repaired. RB-P18-01 (no authentication) recorded. |
| Opus adversarial | `tr-quant-auditor` (model override) — **Claude Opus 5.5**, COMPLETED | repairs hold; 3 new | D1 shadow runs not pinned to their own generation's legacy scores; D2 turnover compared across different time steps; D3 sibling-study trials neither charged nor disclosed; observations (API ordering, UI defaults, ARTIFACT IndexError, matured-outcome check). → pinned, one-step-only turnover, sibling charge `1-(1-q)/(1+siblings)`, listing-id ordering, `matured_ic` reported, guard. |
| Final UX | `tr-ux-auditor` | PASS with 2 defects | Stale inference preview under another model; reload overwriting a newly opened study. → repaired. |
| Final security delta | `tr-security-auditor` | PASS with N1–N5 | N1 DB-only forged tail accepted by the extension tolerance; N2 crash after first commit stranded the log; N3 symlink-following tmp write; N4 kill stale-key race; N5 parser (HTML comments, `~~~`, "revoked" parentheticals). → fsynced pending intent written BEFORE commit (accept only the confirmed or pending head, refuse unanchored models and empty checkpoints), O_EXCL|O_NOFOLLOW atomic writes, kill retry loop, comment/fence state machine. |
| Final quant delta | `tr-quant-auditor` | FAIL (1 mandatory) | A score that never decorrelates made the persistence-aware control look valid while its null was centred near the candidate's own IC (5–8% false adoption in a 70-test-date null). → unresolved persistence makes the control UNDERPOWERED → BLOCKED; empty previous top set undefined; `.get`. |
| Recheck quant | `tr-quant-auditor` | PASS (3 items), residual measured | Reported world BLOCKED; 160 persistent-null worlds 0 adopted; genuine non-persistent signal 10/10 adopted. **Residual:** in a boundary world (factor persistence just resolving, constant listing drift slower than any score) the reviewer measured about 1 adoption in 90–100 worlds (about 1%); recorded as R-P18-06, not claimed to match any nominal alpha. |
| Recheck security | `tr-security-auditor` | PASS items 1–2; 1 mandatory | Ops anchor, crash windows, concurrency, symlinks, kill loop PASS. Register parser's trailing-text clause failed open ("OWNER_ACCEPTED; revoked", owner "YES but revoked"). → retraction wording anywhere withdraws acceptance; scoped "NO for public release" still accepted. Rolling back DB and checkpoint together is accepted (documented trust-boundary limit, same as the P16 registry). |
| Recheck UX | `tr-ux-auditor` (source read) | FAIL (4) | act() recovery fetch unguarded; choosing "no study" did not cancel an in-flight open; tabs could show the previous study's model; number-input validation could silently block submit. → all repaired (identity checks, cancellation, `liveModel`, `noValidate` + visible `formProblems`, unit spec). |

## Honest limits of the review record

- Reviewers could not run Chrome/axe in several rounds (stated in their reports); browser evidence is the executed suites in the ledger.
- The final repairs after the last round (parser fail-open, UI races, form validation) were covered by new regressions and a full final test run; no further independent text review followed them. This is stated rather than implied.
- No human, screen-reader or real-user validation was performed (NOT_TESTED_WITH_USERS / NOT_RUN).
