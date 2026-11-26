"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Search, CornerDownLeft } from "lucide-react";
import clsx from "clsx";
import type { LeaderboardRow } from "@/lib/types";
import { fetchLeaderboard } from "@/lib/api";
import { fmtINR } from "@/lib/format";

const MAX_RESULTS = 8;

export default function CommandPalette() {
  const router = useRouter();
  const [open, setOpen]   = useState(false);
  const [query, setQuery] = useState("");
  const [rows, setRows]   = useState<LeaderboardRow[] | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [hi, setHi]       = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const listRef  = useRef<HTMLUListElement>(null);

  // Loading is a lifecycle of its own, separate from opening and from what the user types.
  //  - requestRef: id of the ONE request whose outcome may still be applied. Every start supersedes the previous one, so a late success or a late error from
  //    an earlier opening (or an earlier Retry) is discarded, whichever order the responses arrive in.
  //  - settledRef: whether the current request has produced an outcome (data or a real error). A settled outcome is kept across openings.
  //  - startedRef: whether this opening already started (or deliberately skipped) its load; it makes the open effect idempotent, so React Strict Mode's
  //    double-invoked effects cannot issue a second request for the same opening.
  //  - openFrame / returnFrame: the animation frames that move focus into the dialog / back to the trigger; each is cancelled when superseded.
  const requestRef = useRef(0);
  const settledRef = useRef(false);
  const startedRef = useRef(false);
  const openFrame = useRef<number | null>(null);
  const returnFrame = useRef<number | null>(null);

  // Global ⌘K / Ctrl+K hotkey
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen(o => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const cancelFrame = useCallback((frame: { current: number | null }) => {
    if (frame.current !== null) { cancelAnimationFrame(frame.current); frame.current = null; }
  }, []);

  const focusInput = useCallback(() => {
    cancelFrame(openFrame);
    openFrame.current = requestAnimationFrame(() => { openFrame.current = null; inputRef.current?.focus(); });
  }, [cancelFrame]);

  // Start (or restart) loading the universe. Only the newest request's outcome is ever applied. There is deliberately no "still mounted" guard: React ignores a
  // state update on an unmounted component, and a guard tied to effect cleanup would also discard an answer that arrives while the palette is merely hidden
  // (<Activity>), leaving it loading forever.
  const load = useCallback(() => {
    const id = ++requestRef.current;
    settledRef.current = false;
    setRows(null);
    setLoadError(false);
    fetchLeaderboard({ limit: 500 })
      .then(data => {
        if (id !== requestRef.current) return;
        settledRef.current = true;
        setRows(data);
        setLoadError(false);
      })
      .catch(() => {
        if (id !== requestRef.current) return;
        settledRef.current = true;
        setRows([]);
        setLoadError(true);
      });
  }, []);

  // Opening: initialise the dialog ONCE per opening (empty query, first row highlighted, focus on the input) and make sure data is on its way. Nothing here
  // depends on the data, so a load finishing never re-runs it: it cannot clear the user's text or take focus back.
  useEffect(() => {
    if (!open) { startedRef.current = false; return; }
    cancelFrame(returnFrame);                                  // defensive: rAF callbacks run in order, so a stale 'focus the trigger' frame would run before the input's anyway
    if (!startedRef.current) {
      startedRef.current = true;
      setQuery("");
      setHi(0);
      if (!settledRef.current) load();
    }
    focusInput();
    return () => cancelFrame(openFrame);                       // hygiene: a focus frame must not outlive the effect that scheduled it (hide, close)
  }, [open, load, focusInput, cancelFrame]);

  useEffect(() => () => { cancelFrame(openFrame); cancelFrame(returnFrame); }, [cancelFrame]);

  const results = useMemo(() => {
    if (!rows) return [];
    const q = query.trim().toLowerCase();
    if (!q) return rows.slice(0, MAX_RESULTS);
    return rows
      .filter(r =>
        r.ticker.toLowerCase().includes(q) || (r.name ?? "").toLowerCase().includes(q)
      )
      .slice(0, MAX_RESULTS);
  }, [rows, query]);

  useEffect(() => { setHi(0); }, [query]);

  // Keep the highlighted row in view
  useEffect(() => {
    listRef.current?.children[hi]?.scrollIntoView({ block: "nearest" });
  }, [hi]);

  const go = useCallback((ticker: string) => {
    setOpen(false);
    router.push(`/stock/${encodeURIComponent(ticker)}`);
  }, [router]);

  const close = useCallback(() => {
    setOpen(false);
    cancelFrame(returnFrame);
    returnFrame.current = requestAnimationFrame(() => { returnFrame.current = null; triggerRef.current?.focus(); });
  }, [cancelFrame]);

  useEffect(() => {
    if (!open) return;
    const onModalKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.preventDefault(); close(); return; }
      if (event.key !== "Tab") return;
      const focusable = [...(dialogRef.current?.querySelectorAll<HTMLElement>("input, button:not([disabled])") ?? [])];
      if (!focusable.length) return;
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onModalKey);
    return () => document.removeEventListener("keydown", onModalKey);
  }, [open, close]);

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape") {
      close();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setHi(h => Math.max(0, Math.min(results.length - 1, h + 1)));   // never below the first slot, also while the list is still empty (loading)
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHi(h => Math.max(0, h - 1));
    } else if (e.key === "Enter" && results[hi]) {
      go(results[hi].ticker);
    }
  }

  return (
    <>
      {/* Trigger */}
      <button
        ref={triggerRef}
        type="button"
        aria-label="Search stocks"
        onClick={() => setOpen(true)}
        className="flex h-8 items-center gap-2 rounded-md border border-border bg-surface-2 px-2.5 text-sm text-muted transition-colors hover:border-border-strong hover:text-text"
      >
        <Search className="h-3.5 w-3.5" />
        <span className="hidden md:block">Search stocks</span>
      </button>

      {/* Palette */}
      {open && (
        <div
          role="presentation"
          className="fixed inset-0 z-[100] bg-black/60 backdrop-blur-sm"
          onMouseDown={e => { if (e.target === e.currentTarget) close(); }}
        >
          <div ref={dialogRef} role="dialog" aria-modal="true" aria-label="Search stocks" className="pop-in mx-auto mt-[14vh] w-[min(560px,calc(100vw-2rem))] overflow-hidden rounded-xl border border-border bg-surface shadow-2xl shadow-black/60">
            {/* Input */}
            <div className="flex items-center gap-2.5 border-b border-border px-4">
              <Search className="h-4 w-4 flex-shrink-0 text-muted" />
              <input
                aria-label="Search ticker or company"
                ref={inputRef}
                type="text"
                value={query}
                onChange={e => setQuery(e.target.value)}
                onKeyDown={onKeyDown}
                placeholder="Jump to ticker or company…"
                className="h-12 w-full bg-transparent text-sm text-text placeholder-muted focus:outline-none"
              />
              <button type="button" onClick={close} aria-label="Close search" className="min-h-11 min-w-11 rounded border border-border text-text-dim">×</button>
            </div>

            {/* Results */}
            <ul ref={listRef} className="max-h-80 overflow-auto py-1.5">
              {rows === null && (
                <li className="px-4 py-6 text-center text-sm text-muted">Loading…</li>
              )}
              {loadError && (
                <li role="alert" className="px-4 py-6 text-center text-sm text-muted">
                  Search data is unavailable. <button type="button" className="min-h-11 rounded border border-border px-3 text-text" onClick={() => { load(); focusInput(); }}>Retry search</button>
                </li>
              )}
              {rows !== null && !loadError && results.length === 0 && (
                <li className="px-4 py-6 text-center text-sm text-muted">
                  No matches for “{query}”
                </li>
              )}
              {results.map((r, i) => {
                const pct = r.pct_change_1d != null ? r.pct_change_1d * 100 : null;
                return (
                  <li key={r.ticker} onMouseEnter={() => setHi(i)}>
                    <button type="button" onClick={() => go(r.ticker)} className={clsx("flex min-h-11 w-full items-center gap-3 px-4 py-2.5 text-left", i === hi ? "bg-accent/10" : "")}>
                    <div className="min-w-0 flex-1">
                      <div className="font-mono text-[13px] font-semibold text-text">
                        {r.ticker}
                      </div>
                      <div className="truncate text-xs text-muted">{r.name ?? "—"}</div>
                    </div>
                    {r.rs_rank != null && (
                      <span className="flex-shrink-0 text-xs tabular-nums text-muted">
                        RS {r.rs_rank.toFixed(0)}
                      </span>
                    )}
                    <span className="flex-shrink-0 text-sm tabular-nums text-text-dim">
                      {r.last_price == null ? "—" : `₹${fmtINR(r.last_price)}`}
                    </span>
                    {pct != null && (
                      <span className={clsx(
                        "w-16 flex-shrink-0 text-right text-xs font-semibold tabular-nums",
                        pct >= 0 ? "text-bull" : "text-bear"
                      )}>
                        {pct >= 0 ? "+" : ""}{pct.toFixed(2)}%
                      </span>
                    )}
                    {i === hi && (
                      <CornerDownLeft className="h-3.5 w-3.5 flex-shrink-0 text-muted" />
                    )}
                    </button>
                  </li>
                );
              })}
            </ul>

            {/* Footer hints */}
            <div className="flex items-center gap-3 border-t border-border bg-bg/40 px-4 py-2 text-[11px] text-muted">
              <span><kbd className="font-mono">↑↓</kbd> navigate</span>
              <span><kbd className="font-mono">↵</kbd> open</span>
              <span><kbd className="font-mono">esc</kbd> close</span>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
