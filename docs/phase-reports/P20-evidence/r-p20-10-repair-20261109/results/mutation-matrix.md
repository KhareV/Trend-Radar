# Negative controls (mutants applied to the FINAL component, run against p20-palette-lifecycle + p06 search specs, component restored byte-identical after each)

| Mutant | Meaning | Result |
|---|---|---|
| N1 original buggy implementation | pre-repair component | **19 failed** / 27 passed |
| N2 wrong focus destination | open focuses the trigger | **42 failed** |
| N3 input reset after typing | `setQuery("")` when data arrives | **8 failed** |
| N4 stale error overwrites success | id guard removed in `.catch` (= reviewer B3) | **2 failed** |
| N5 incorrect data from a previous opening | id guard removed in `.then` | **6 failed** |
| N6 focus stolen on completion | `focusInput()` in `.then` | **4 failed** |
| N7 Retry does not move focus | | **2 failed** |
| N8 close does not return focus | | **13 failed** |
| N9 reopen keeps old query | `startedRef` never reset | **14 failed** |
| N10 reload on every opening | settled outcome not kept | **8 failed** |
| N11 document-level Escape removed | | **4 failed** (survived until a test with focus on Close was added) |
| M1 `startedRef` guard removed | Strict/Activity double-run | **2 failed** (killed only after the Activity harness was added) |
| M6 error not marked settled | | **2 failed** |
| M8 highlight clamp removed | the regression the reviewer found | **2 failed** |
| A3 outcome dropped after effect cleanup | the `mountedRef`-style bug | **10 failed** |
| A4 open effect depends on `rows` again, guard off | the original defect shape | **13 failed** |
| B1 focus re-seat only on first init | Activity re-show must re-seat focus | **1 failed** |
| M4 return-frame not cancelled on reopen | | survives — EQUIVALENT (rAF callbacks run in registration order, so the stale frame runs before the newer input-focus frame) |
| M5 open-frame cleanup removed | | survives — EQUIVALENT (stale frame hits a detached/hidden input) |
| M7 input-level Escape removed | | survives — EQUIVALENT (document handler also closes) |
| B2 return-frame cleanup on unmount removed | | survives — EQUIVALENT hygiene |
