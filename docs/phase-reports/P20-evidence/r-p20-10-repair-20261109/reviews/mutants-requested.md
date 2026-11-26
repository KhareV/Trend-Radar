# Requested extra mutants (apply each alone to frontend/components/CommandPalette.tsx, run p20-palette-lifecycle + p06 search specs, restore)
Expectation noted after each; "SURVIVE" means I predict no test fails (which would document a gap, not a bug).

M1 (startedRef guard is dead code on shipped paths; expect SURVIVE)
  old: `    if (!startedRef.current) {`
  new: `    if (true) {`
M2 (startedRef reset; expect KILLED by reopen-resets-query / repeated cycles)
  old: `    if (!open) { startedRef.current = false; return; }`
  new: `    if (!open) { return; }`
M3 (mountedRef guards; expect SURVIVE: no test unmounts the palette)
  old: `        if (!mountedRef.current || id !== requestRef.current) return;` (both occurrences)
  new: `        if (id !== requestRef.current) return;`
M4 (returnFrame not cancelled on reopen; expect KILLED by "closing and reopening in the same moment")
  old: `    cancelFrame(returnFrame);\n    if (!startedRef.current) {`
  new: `    if (!startedRef.current) {`
M5 (open-frame cleanup removed; expect SURVIVE or killed only by timing)
  old: `    return () => cancelFrame(openFrame);`
  new: `    return undefined;`
M6 (error not marked settled; reopen after error would refetch; expect KILLED by "failure that arrives while closed")
  old: `        settledRef.current = true;\n        setRows([]);\n        setLoadError(true);`
  new: `        setRows([]);\n        setLoadError(true);`
M7 (Escape only via document listener removed from the input handler; expect SURVIVE, redundant path)
  old: `    if (e.key === "Escape") {\n      close();\n    } else if (e.key === "ArrowDown") {`
  new: `    if (false) {\n    } else if (e.key === "ArrowDown") {`
M8 (ArrowDown clamp; reproduces the hi=-1 defect from the other side. Candidate FIX, expect probe/new test to pass and no existing test to fail)
  old: `      setHi(h => Math.min(results.length - 1, h + 1));`
  new: `      setHi(h => Math.max(0, Math.min(results.length - 1, h + 1)));`
