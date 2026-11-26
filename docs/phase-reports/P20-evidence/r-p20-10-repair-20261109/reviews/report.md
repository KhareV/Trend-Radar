# Review 3: R-P20-10 legacy search palette (CommandPalette.tsx + p20-palette-lifecycle.spec.ts + p06 changes)

Verdict: FAIL (scoped). One MANDATORY defect newly exposed by the fix (highlight stuck at -1), plus residuals. The lifecycle design itself is sound.

Executed: eslint on both files clean; p20 (20 tests) + p06 file = 36/36 pass on legacy config (port 3100, workers=2, 16 s). Own scratch probes (read-only, in review3/probe/): P1, P2, P3, axe/layout at 390/768/1024/1440.
Not executed: stress loops, original-component runs, mutants (none applied; I did not mutate the repo). Mutants requested in mutants-requested.md.

## 1. Lifecycle correctness: VERIFIED_WITH_CONCERN
Static read plus 36 passing tests.
- Deps of open effect [open, load, focusInput, cancelFrame] are all stable useCallbacks with [] / [cancelFrame] deps, so effect runs once per open change. No stale closure: load/focusInput close over refs and setters only. onKeyDown/go use per-render values.
- startedRef: reset in the open=false run of the effect. React flushes passive effects before processing the next update, so close then reopen in consecutive renders always passes through the false run. Ctrl+K twice in one batch is a no-op toggle (no effect run, dialog simply stays), correct. Overlay mouse-down, Esc, go(), Ctrl+K all end in open=false then the same reset.
- Data completion touches only setRows/setLoadError and refs, never query/hi/focus. No async path can clobber query/focus. VERIFIED (tests 1,2,3 executed).
- load() calling setRows(null)/setLoadError(false) inside the effect: safe (one extra render, same values when pending; lint rule react-hooks/set-state-in-effect did not flag, eslint clean).
- Retry while another request pending: impossible; the Retry button exists only when loadError is true, which only a settled current request sets. Retry supersedes via id. Late older outcome discarded. VERIFIED.
- Superseded request that eventually succeeds while the newer one fails: user sees the error although valid data was received (discarded by design). RESIDUAL R1.
- Unmount with pending request: mountedRef false, nothing applied; Strict remount sets it true again. Not covered by any test (layout never unmounts). RESIDUAL.
- rAF handles: focusInput cancels the previous openFrame; open-effect cleanup cancels it on close; close() cancels/replaces returnFrame; open effect cancels returnFrame; unmount cleanup cancels both. Retry's focusInput while the dialog stays open is fine; Esc afterwards cancels it via cleanup. Esc on the input fires close() twice (React handler + document listener), idempotent. VERIFIED statically.
- startedRef is effectively dead on shipped paths: deps are stable, so the effect only re-runs when `open` changes; Strict Mode double-invoke happens only at mount where open=false. It only matters under Activity hide/show or Fast Refresh. Not a defect; see requirement 10 (M1 predicted to survive).
- Focus after go(): setOpen(false) with no return frame; input unmounts, focus falls to body until navigation completes. Same as original. RESIDUAL.
- Focus after Ctrl+K close: EXECUTED probe P2: activeElement = BODY. close() is not used by the hotkey path. Same as original, but it is a keyboard-only focus loss the new suite titles "Ctrl+K toggles" without covering. RESIDUAL R2 (fix: route hotkey close through close(), or return-focus in the open effect cleanup).
- Overlay close: see PROBLEM in section 2 (overlay is not full-viewport).

## 2. Regressions vs original / accessibility: PROBLEM
### MANDATORY M-1: highlight index goes to -1 during Loading and is no longer repaired when data arrives (newly exposed by this fix)
onKeyDown ArrowDown does setHi(h => Math.min(results.length - 1, h + 1)). While rows===null, results.length is 0, so hi becomes -1. In the original, the buggy [open, rows] effect re-ran setHi(0) when rows arrived, masking it. Now nothing resets hi on completion (only the [query] effect does), so after load: no row highlighted, no Enter icon, Enter does nothing, arrow keys then fix it only after ArrowDown.
EXECUTED probe P1 (open, ArrowDown during Loading, release success with 2 rows, 2 rAF): HIGHLIGHT_FLAGS [false,false], pressing Enter left URL at /docs. Same result with failure+Retry path and with a no-match query.
Existing tests do not catch it (no test presses arrows before data arrives; the arrow test settles first). Owner requirement (11) keyboard navigation and "highlight" in the defect text are affected.
Fix: clamp: `setHi(h => Math.max(0, Math.min(results.length - 1, h + 1)))` (mutant M8), or derive `const active = results.length ? Math.min(Math.max(hi,0), results.length-1) : 0` and use it for rendering, Enter and scrolling. New test: open, ArrowDown while Loading, settle success, expect first row class bg-accent and Enter navigates to /stock/AAA; also ArrowDown then type no-match then clear.

### Pre-existing, found while testing (RESIDUAL R3, but notable): the dialog overlay is NOT full viewport
EXECUTED P3 and layout probe: overlay `fixed inset-0` is rendered inside `<nav class="sticky ... backdrop-blur-xl">` (layout.tsx line 58/71). backdrop-filter makes nav the containing block, so the overlay rect is x0 y37 w1280 h56; elementFromPoint at the right edge of the viewport returns MAIN; a click on the visible page outside the dialog does not close it (probe P3: dialog count stays 1). Screenshot at 390px: review3/shot-390.png shows page content undimmed and interactive behind an aria-modal dialog. Not touched by this repair and unchanged from original, but "overlay mouse-down close" and "modal" are only true inside the 56 px strip, and the new suite cannot test it. Fix: render the overlay with createPortal(document.body) (or move the palette out of the nav). Scoped axe on [role=dialog] at 390/768/1024/1440 with data: 0 violations (EXECUTED). Dialog stays within viewport, no horizontal scroll at the four widths (EXECUTED).
- Retry now moves focus to the input (improvement; originally focus fell to body).
- role=alert announced once (test 14 passes), error kept across reopenings (same as original: rows=[] never refetched). Reopen while pending now issues a second 500-row request (original did too, but its older response could win). Deterministic now: newest wins. Acceptable; see R1.
- Newly worse: nothing in markup. Pre-existing: "Loading…" and "No matches" and result counts have no role=status/aria-live (RESIDUAL R4); role=alert li inside ul overrides listitem; Escape during IME composition closes; Tab trap does not cover focus resting on body (click on non-focusable dialog area then Tab) and the background is not inert (R3 related). Reduced motion: .pop-in is animation:none and a global prefers-reduced-motion rule exists; fine.

## 3. Test quality
Harness: deferred routes, x-call header, per-call arrival tracking, 2 rAF flush. Sound; no sleeps; settle() waits for that call's body arrival so it cannot be satisfied by another call. Minor races: (a) hotkey test toPass loop presses Ctrl+K again if the dialog is not visible within 400 ms, which on a very slow machine could toggle it closed (RESIDUAL, low); (b) a held request longer than the page 4 s fetch timeout would hang settle (tests are well below); (c) `process.cwd()` reading next.config.js assumes the run directory.
Coverage per owner requirement:
1 typed before load: COVERED (test 1, mobile+desktop, real keystrokes, asserts text kept, focus on Close kept, filter applied).
2 completes while typing: COVERED (test 2).
3 focus moved before completion: COVERED (tests 1,3, real Tab and programmatic focus).
4 success after reopen: COVERED (reopen tests; closing-with-pending test).
5 old fails after newer succeeds: COVERED (test 142).
6 reverse order: COVERED (127 and 156 forward order).
7 close with pending: COVERED (169, 287).
8 reopen while old pending: COVERED (127,142,156,342).
9 repeated cycles: COVERED (203: 5 cycles, 1 request, reset, focus; 221 fast reopen). Does not combine cycles with a pending request.
10 Strict Mode: NOT genuinely covered. Test 342 asserts reactStrictMode regex and request counts. Strict double-invocation happens only at mount, when open is false, so nothing in the open effect is exercised; it would pass on an implementation without startedRef (predict M1 survives). Also name overstates. Strongest feasible: (a) unit/component test with a DOM env (jsdom + RTL are not installed; adding devDependencies needs owner approval) rendering <StrictMode><CommandPalette/></StrictMode>, opening by Ctrl+K, counting fetch calls; plus <Activity mode> hidden then visible (React 19.2+) while open=true to re-run effects with preserved state and assert no second request, query not cleared, focus on input; or (b) a flag-gated dev-only harness page rendering the palette inside <Activity> with a toggle button, driven by Playwright. Either kills "remove startedRef". If that is not wanted, rename test 342 to "one request per opening" and record Strict Mode as NOT_TESTED in the report.
11 keyboard nav + Escape: PARTIAL. Arrow/Enter/Esc/Tab/Shift+Tab covered after load; missing: arrows before load (finds M-1), Esc from result buttons, Ctrl+K close focus, Enter on no-result, overlay close.
12 empty/loading/success/failure: COVERED (235,248). "Empty" (rows [] success without error, i.e. no-match for empty query) is not separately asserted.
13 real vs programmatic focus: COVERED (1 vs 3).
14 screen reader: PARTIAL: dialog name/modal and single role=alert (MutationObserver counts alert nodes added once) are covered; loading and success are not announced (no live region), untested because absent.
15 mobile and desktop: PARTIAL: only 3 of 20 tests run at both 390 and 1280; the ordering tests run at the default Desktop Chrome size. 768/1024/1440 not exercised for the palette (my axe/layout probe did, clean).
Weak or vacuous items: test 300 asserts `["Close search","button"]` and "inside dialog" after Shift+Tab, accepts almost any result button (low). Test 263 title says Ctrl+K toggles but never closes with it. p06 converted test is valid (holds the gate until the user acts, no timing workaround); the "load must not move focus" claim there is meaningful.

## 4. Findings classification
- M-1 highlight -1 after loading: MANDATORY (regression exposed by this fix; fix is a one-line clamp plus a test).
- Test 342 name/claim for Strict Mode: MANDATORY to correct the claim (rename or add a real test); implementing the Activity-based test is RESIDUAL.
- R1 reopen-while-pending supersedes (discards a good older answer, doubles load, resets 4 s timer). RESIDUAL: deliberate and owner-acknowledged; better: reuse in-flight promise and only restart after a settled outcome or Retry. Note no AbortController support in fetchLeaderboard.
- R2 Ctrl+K close and go() leave focus on body. RESIDUAL (unchanged from original).
- R3 overlay confined to nav by backdrop-filter, page behind not dimmed/inert/closable by outside click. RESIDUAL for this defect but a real a11y/modal defect; recommend portal.
- R4 no live region for Loading/results. RESIDUAL (pre-existing).
- Unmount-with-pending untested; hotkey-test toggle race; mutants M1/M3/M5 likely survive. RESIDUAL.

Requested mutants: see /private/tmp/claude-501/-Users-Home-Downloads-trendradar-milestone-1-Trend-Radar/8c7ace59-c0a0-43b0-b216-3391e386eaa0/scratchpad/review3/mutants-requested.md (M1-M8; M8 is a candidate fix).
Probe sources: /private/tmp/claude-501/-Users-Home-Downloads-trendradar-milestone-1-Trend-Radar/8c7ace59-c0a0-43b0-b216-3391e386eaa0/scratchpad/review3/probe/probe.spec.ts and probe2.spec.ts.
Browser: Playwright Chrome executed (legacy config). Screen reader / human testing: NOT_RUN.
