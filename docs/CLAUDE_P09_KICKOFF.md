# Start in Claude Code: P08 final acceptance and full P09 execution

**User intent:** In a **single Claude Code conversation**, continue the same local TrendRadar repository without recloning, resetting, committing or pushing.

Read `CLAUDE.md`, `AGENTS.md`, `docs/CLAUDE_CODE_MIGRATION.md`, `docs/CODEX_PHASE_CONTROLLER.md`, `docs/IMPLEMENTATION_PROGRESS.md`, `docs/phase-reports/P08.md` and P08 source/test changes. Read the actual canonical 22-phase package manifest and the ENTIRE P08 and P09 standalone prompts. Confirm P09 prerequisites and verify the installed subagents.

I **conditionally authorize owner acceptance of P08 for the verified technical/synthetic-fixture scope**, but ONLY if you independently audit the complete canonical P08 acceptance matrix, run applicable checks, and resolve all locally fixable defects. Continue fix → retest → independent review loops as necessary; do not stop for a correctable defect. Never claim human or real-data validation. If P08 has a genuine unresolved acceptance blocker, STOP without starting P09.

If P08 passes, record its owner acceptance precisely for that limited scope in its phase report and progress documents. Then implement P09 — Stock Evidence, Quantitative Risk and Comparisons — **fully** following the canonical P09 standalone prompt, not an abbreviated checklist. Use the P01–P08 actual architecture and existing components rather than parallel or duplicate registries, rights logic, or caches.

Specifically verify exact factor attribution and versioned methods; source/quality provenance; observed/missing/contradictory evidence; PIT factor/rank transitions; descriptive volatility/drawdown/recovery/beta/gaps/liquidity risk math using independently hand-calculated golden vectors; benchmark/date alignment, split adjustment and invalid input handling; two–five stock synchronized comparisons; historic cohort/generation comparability; accessibility, error/offline states and legacy v1 links. Future context, events and AI must be clearly marked NOT_CONNECTED unless implemented in another accepted phase. Avoid forecasts, personalized position sizing and claims of predictive performance.

**Model split:** main Sonnet coordinator; delegate Haiku exploration only when useful; Sonnet implementer/test engineer bounded non-overlapping tasks; Sonnet high-effort quantitative and security independent reviews; Sonnet UX review for frontend. Opus only if explicitly supported and authorized. Agents must actually execute before being credited.

**Testing:** Python 3.12 full pytest suite, P09 focused tests, complete frontend unit/lint/typecheck/production builds, real Chrome a11y/responsive and 2/5 comparison interaction tests, OpenAPI contract tests, synthetic rights revocation, snapshot/offline consistency, migrations if changed, and production dependency audit. Track exact counts and statuses. Fix identified defects and rerun until mandatory locally executable criteria pass. No invented evidence.

Update P09 report, implementation progress, architecture/API/methodology/testing/risks/decision/controller records, with clear remaining external authorizations. Leave P09 `AWAITING_OWNER_ACCEPTANCE` for the next command. Preserve extensive uncommitted work, do not run production scans, commit, push, deploy, pay for an API, or publish licensed data.

**STOP after P09**. Do not begin P10. Return: P08 final accepted state; P09 work-package evidence; exact files/tests; specialist review/fixes; unresolved gates and P09 owner-acceptance readiness.
