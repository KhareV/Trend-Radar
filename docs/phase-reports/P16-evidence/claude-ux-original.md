P16 /research UX/a11y/honesty audit. Nothing in the repo was edited. My scratch files are in /tmp/scr/audit_u/ (t/*.spec.ts, playwright.config.ts, fx/p16.json, s_*.png). Next dev server on port 3202 only; no network beyond localhost.

## Commands and counts
- `npm run lint` (eslint --max-warnings=0): clean. `npm run typecheck` (tsc --noEmit): clean.
- `playwright.v2-lab.config.ts`: 44 passed, 0 failed (50.8s).
- `playwright.v2-lab-live.config.ts` (real FastAPI, no mocking): 1 passed.
- My own specs (Chrome, route-mocked with the real fixture JSON):
  - axe, all rules, 2 "themes" x widths 390/768/1024/1440 x 11 views (searched and tested experiments, factor outcomes, blocked; tabs Overview, Performance, Walk-forward, Manifests, Trades, Compare, Export, Factor outcomes): 88 scans, 0 violations, 0px page horizontal overflow.
  - Zoom equivalents (640px and 320px viewports) on Overview/Performance/Walk-forward/Trades: 0 overflow.
  - Hostile server strings (RLO bidi, 1960-char unbroken text, `<img onerror>`): no dialogs, no img elements, 0 overflow.
- Browser execution was real (Chrome via Playwright). Human screen-reader and user study: NOT_RUN.

## Findings

### MEDIUM

**1. Focus is lost after confirming the single-use test.**
- Where: `frontend/components/lab/LabClient.tsx:44` (`test()`: `setConfirm(false); setTimeout(() => testButton.current?.focus(), 0)` followed by `act("test")`). The button is `disabled` while `busy`, so `.focus()` is a no-op. The state then becomes TEST_EVALUATED and the button is disabled permanently.
- Repro: open a SELECTED_TEST_PENDING experiment, click "Run held-out test", click "Evaluate once". Measured: `document.activeElement` is `MAIN` while busy and `MAIN` after completion.
- Cancel and Escape do return focus correctly (to "Run held-out test"). Only the confirm path is broken.
- Fix: after the act resolves, focus `#lab-flow-h` (as register/open do) or the flow-state paragraph (`tabIndex=-1`). Do not target a disabled control.

**2. Undefined or missing numbers become 0 or a bare dash in several places, contradicting the "never 0 or blank" rule.**
- `Performance.tsx:106` charges paid, taxes paid: `money(asNum(...) ?? 0)` renders "0" if the field is absent or non-numeric.
- `Performance.tsx:107` traded value `?? 0`; `:108` participation and cap `pct(... ?? 0, 1)` render "0.0%".
- `Performance.tsx:110` regime mean `pct(... ?? 0)` renders "0.00%".
- `Performance.tsx:31-32` (GateNotice) `pct(asNum(gate.coverage) ?? 0, 0)`, `minimum`, `stale_share` and similar render "0%".
- `Performance.tsx:123` factor outcome coverage `?? 0`.
- `format.ts:34` `dec()` returns a bare "—" for a non-number. It feeds cost drag (`Performance.tsx:106`), annualised one-way turnover, effective names, HAC mean/se/t, IC regime mean, and the Trades fill price, quantity, charges, tax and slippage cells (`Trades.tsx:28-38`).
- The strict parser (`parse.ts` checkStates) protects `state`/`value` pairs, but these paths read raw numbers and are not covered by it.
- Repro: mock `costs.charges` or `gate.coverage` as null or absent. The page shows 0 and `parse` does not reject it.
- Fix: replace `?? 0` with a helper that returns "undefined (not reported)". Make `dec`/`pct` fallbacks return "undefined (not reported)" instead of "—" or 0.

**3. Client text validation does not mirror the server's text rule, so a valid-looking form can be rejected with a generic message.**
- `spec.ts:87` regex excludes `\u0000-\u0008, \u000b, \u000c, \u000e-\u001f, \u007f, ​-‏, ‪-‮, ⁦-⁩, ﻿`.
- It passes TAB (0x09), CR (0x0d), C1 controls (0x80-0x9f), U+00AD, U+2060, U+061C, U+206A-206F and private-use U+E000.
- I confirmed with the backend's `ExperimentSpec` that title `abc\tdef`, `\r`, `\x85`, U+00AD, U+2060 and U+E000 are each rejected (the server bans Unicode categories Cc, Cf, Cs, Co, Cn except "\n").
- Result: a paste containing a tab or soft hyphen in the title, hypothesis or null hypothesis passes client checks, then returns 422. The user sees only the generic "The server rejected that request" plus CODE_TEXT, which says "The specification is not valid." and does not name the field.
- Fix: validate with `\p{Cc}|\p{Cf}|\p{Cs}|\p{Co}|\p{Cn}` (flag `u`), minus "\n", after NFC normalisation. Also map a 422 to its field if the server returns one.

**4. The "light theme" accessibility coverage is vacuous.**
- `app/globals.css:6` sets `color-scheme: dark` and there is no light stylesheet. `emulateMedia({colorScheme:"light"})` changes nothing.
- My "light" screenshot (`/tmp/scr/audit_u/s_light_valperf.png`) is identical in appearance to the dark one.
- The repo test at `p16-lab.spec.ts:552` ("the light theme...") therefore tests dark again.
- This is not a defect in the UI if the product is dark-only. The requirement to check "dark/light" is satisfied only for dark. Say so in the report and drop the false "light" claim from the test name or docs.

### LOW

**5. The unbiased-estimate caveat on validation windows is in muted text.**
- The caveat that a validation window is "not an unbiased estimate" appears in the `Section` hint (`Performance.tsx:63`, `WINDOW_NOTE`) and the picker hint (`ResultTabs.tsx:32`) as small muted text. There it competes with a bold headline value (`headline-value`).
- The only bordered note nearby says the held-out test has not been evaluated.
- It is present, not hidden, and axe contrast passes. A bordered `Note` with "SELECTED ON VALIDATION: not an unbiased estimate" directly above the headline would be more unmistakable.

**6. The negative-control strip has no tabular alternative for the draws.**
- `Charts.tsx:36-46` `Strip` has an `aria-label` with only min, max and the strategy value. The individual draws are not in a table.
- The control summary text gives k of n, so the key fact is accessible. Add a `<details>` data table as `Chart` has.

**7. Timeout on the held-out test does not reload state.**
- After a TIMEOUT or network failure of POST /test, the UI shows the error text and re-enables "Run held-out test" while the server may have consumed the single use (`LabClient.tsx:45`, act catch).
- A second click is harmless: the server is idempotent, and the dialog is required again. Still, auto-calling `reload` after TIMEOUT or OFFLINE for lock, search and test would show the true state.

**8. Walk-forward per-fold results can go stale.**
- The `useLatest` state for per-fold trials in `WalkForward.tsx:11` persists while the same experiment is searched again (for example after SEARCH_INCOMPLETE, then continue). `ResultTabs` is keyed only by `experiment_id`.
- Key by `refreshKey`, or clear it when `exp.trials_recorded` changes.

**9. The synthetic banner depends on a server label.**
- `Overview.tsx:8-11`: the `SyntheticBanner` renders only if `labels` includes SYNTHETIC_EXAMPLE. Before an experiment is open it also depends on `data.mode === "FIXTURE_SYNTHETIC_ONLY"`.
- A payload with the label absent (for example a partial payload) renders no banner on any result view.
- The banner is fixed to the top of every result view and shown in the open experiment, and the fixture does carry the label, so this is hardening: fail closed (show a banner "data provenance not declared") when the label is missing.

**10. A single malformed list item hides the whole experiment list.**
- When one item fails parsing (title over its cap), `#lab-open-select` disappears and the page says "The experiment list could not be loaded". This is fail-closed and acceptable, but it also hides the good items.

## Verified OK (exercised)

- **Honesty:**
  - SYNTHETIC_EXAMPLE banner appears at the top of the page and above the tabs on every tab and view I scanned: blocked, factor and simulation experiments. The workflow only offers steps the state allows.
  - The held-out headline sits next to its interval, or an explicit "no interval available (reason)", plus sample counts, coverage gate, and a "random draws at least as good" share that is defined in words.
  - Configurations tried is shown with the Holm, BH and Reality Check evidence, the p-value definition, and the Reality Check candidate.
  - PREVIOUSLY_EXPOSED_WINDOW has a bordered warning in Workflow, Overview, Manifests, report and Compare.
  - A FAILED test and a FAILED coverage gate each have bordered notes saying values are undefined, not zero.
  - Cost schedule is shown as UNVERIFIED_ASSUMPTION and as a "Placeholder assumptions" note.
  - Bold or coloured good/bad styling is not used; charts are neutral.
  - There is no use of "edge", "profitable", "outperform" or "beat" except the neutral "BEATS_BENCHMARK" option. "Alpha" appears only in the negated claims sentence.
  - Default tab is Overview, not Performance. Validation folds are labelled "(search window)", and the picker hint says "not an unbiased estimate".
- **Single use:** double-clicking "Evaluate once" produced exactly 1 POST /test. The dialog closes on first click. The test button is disabled while busy and after TEST_EVALUATED, and "a second run is not offered". Re-entrancy is blocked: Open, Lock, Search and Reload are disabled while busy.
- **Dialog:** opens with focus on Cancel; Tab cycles Cancel and "Evaluate once" and wraps in both directions; Esc closes and returns focus to "Run held-out test".
- **Stale race:** opening a slow (1.5s) experiment and then a fast one: the final display is the fast one (latest request wins).
- **Charts:** benchmark nulls break the path (no forward fill) and appear as "undefined" in the data table. Every Chart has a figure, caption, legend and a `<details>` data table. Dash patterns, not colour, distinguish series.
- **Security in the browser:** no storage keys are written (repo test plus the code; the only storage is the nav density preference, pre-existing); all server text is rendered as text nodes, never as a link. Download goes through a blob URL with a sanitised filename. Bidi and control characters are stripped by `parse.ts` `free()`. Huge strings do not overflow the page.
- **Hypothesis builder:**
  - The server-side count of 6 grid keys, whole numbers for `top_n`, the 50 values per list, the 200 configuration limit, ID patterns, and the date and instant rules are mirrored in `spec.ts`.
  - The signal builder offers only the 9 allowlisted operators, with arities enforced, and its output is built by `toAst` (fields foreign to an operator are never emitted).
  - The server verdict is shown with a "the expression changed after this check" mark.
- **Other:** tab list ARIA with arrow, Home and End keys; persistent live regions and alerts; `prefers-reduced-motion` handled in globals.css (lab components use no animations); targets at least 44px (`min-h-11`); tables in focusable labelled regions that scroll inside themselves. 429, 409, 415, INVALIDATED, BLOCKED, withheld rights, offline and timeout states are covered by the repo's 44 passing tests (I did not re-derive each).
- **Nav:** when the flag is off, nav shows plain "Research · unavailable" text (readable, not only in a `title`); `next.config.js` rewrites /research to a missing path when either flag is off (404 before render).