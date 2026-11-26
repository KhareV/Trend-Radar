import sys
B='/private/tmp/claude-501/-Users-Home-Downloads-trendradar-milestone-1-Trend-Radar/8c7ace59-c0a0-43b0-b216-3391e386eaa0/scratchpad/sim/'
p='components/CommandPalette.tsx'; s=open(B+'pal/CommandPalette.fixed.tsx').read()
def sub(old,new):
    global s
    assert old in s, old
    s=s.replace(old,new,1)
m=sys.argv[1]
G="id !== requestRef.current"
if m=='N1_original_buggy': s=open(B+'CommandPalette.orig.tsx').read()
elif m=='N2_wrong_focus_destination': sub("inputRef.current?.focus(); });\n  }, [cancelFrame]);","triggerRef.current?.focus(); });\n  }, [cancelFrame]);")
elif m=='N3_input_reset_after_typing': sub("        settledRef.current = true;\n        setRows(data);","        settledRef.current = true;\n        setQuery(\"\");\n        setRows(data);")
elif m=='N4_stale_error_overwrites': sub("      .catch(() => {\n        if (id !== requestRef.current) return;","      .catch(() => {")
elif m=='N5_previous_opening_data': sub("      .then(data => {\n        if (id !== requestRef.current) return;","      .then(data => {")
elif m=='N6_focus_stolen_on_completion': sub("        settledRef.current = true;\n        setRows(data);","        settledRef.current = true;\n        focusInput();\n        setRows(data);")
elif m=='N7_retry_does_not_move_focus': sub("onClick={() => { load(); focusInput(); }}","onClick={() => { load(); }}")
elif m=='N8_close_does_not_return_focus': sub("returnFrame.current = requestAnimationFrame(() => { returnFrame.current = null; triggerRef.current?.focus(); });","returnFrame.current = null;")
elif m=='N9_reopen_keeps_old_query': sub("if (!open) { startedRef.current = false; return; }","if (!open) { return; }")
elif m=='N10_reload_on_every_opening': sub("if (!settledRef.current) load();","load();")
elif m=='N11_document_escape_removed': sub('if (event.key === "Escape") { event.preventDefault(); close(); return; }','')
elif m=='M1_started_guard_removed': sub("    if (!startedRef.current) {","    if (true) {")
elif m=='M4_return_frame_not_cancelled_on_reopen': sub("    cancelFrame(returnFrame);\n    if (!startedRef.current) {","    if (!startedRef.current) {")
elif m=='M5_open_frame_cleanup_removed': sub("    return () => cancelFrame(openFrame);","    return undefined;")
elif m=='M6_error_not_settled': sub("        settledRef.current = true;\n        setRows([]);\n        setLoadError(true);","        setRows([]);\n        setLoadError(true);")
elif m=='M7_input_escape_removed (equivalent: document handler also closes)': sub('    if (e.key === "Escape") {\n      close();\n    } else if (e.key === "ArrowDown") {','    if (false) {\n    } else if (e.key === "ArrowDown") {')
elif m=='M8_clamp_removed': sub("Math.max(0, Math.min(results.length - 1, h + 1))","Math.min(results.length - 1, h + 1)")
elif m=='A3_outcome_dropped_after_effect_cleanup': sub("    return () => cancelFrame(openFrame);","    return () => { cancelFrame(openFrame); requestRef.current++; };")
elif m=='A4_original_defect_shape (effect depends on rows, guard off)': sub("    if (!startedRef.current) {","    if (true) {"); sub("  }, [open, load, focusInput, cancelFrame]);","  }, [open, load, focusInput, cancelFrame, rows]);")
elif m=='B1_focus_only_on_first_init': sub("      if (!settledRef.current) load();\n    }\n    focusInput();","      if (!settledRef.current) load();\n      focusInput();\n    }")
elif m=='B2_return_frame_cleanup_removed': sub("cancelFrame(openFrame); cancelFrame(returnFrame); }, [cancelFrame]);","cancelFrame(openFrame); }, [cancelFrame]);")
else: raise SystemExit('unknown '+m)
open(p,'w').write(s)
