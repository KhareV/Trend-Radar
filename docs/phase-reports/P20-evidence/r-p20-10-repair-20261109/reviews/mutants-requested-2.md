# Requested mutants, round 2 (apply each alone to frontend/components/CommandPalette.tsx; run p20 + p06)

B1 focus re-seat only on first init (Activity show must re-seat focus; expect KILLED by the Activity "focus returns to the input" test)
  old:
      if (!settledRef.current) load();
    }
    focusInput();
  new:
      if (!settledRef.current) load();
      focusInput();
    }

B2 returnFrame cleanup on unmount/hide removed (expect SURVIVE as equivalent; only confirms hygiene)
  old: `  useEffect(() => () => { cancelFrame(openFrame); cancelFrame(returnFrame); }, [cancelFrame]);`
  new: `  useEffect(() => () => { cancelFrame(openFrame); }, [cancelFrame]);`

B3 stale-id guard removed only on the error branch (expect KILLED by "old request failing after a newer one succeeded", both widths)
  old (second occurrence, in .catch): `        if (id !== requestRef.current) return;`
  new: `        /* no guard */`
