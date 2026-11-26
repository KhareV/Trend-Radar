"use client";
import { useCallback, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { MonitorApiError, type FailureKind } from "@/lib/monitor/api";
import { browserStore, type Snapshot } from "@/lib/monitor/store";
import { emptyState } from "@/lib/monitor/state";

export const btn = "min-h-11 rounded border border-border bg-surface-2 px-3 text-sm text-text hover:bg-surface disabled:cursor-not-allowed disabled:opacity-60";
export const field = "min-h-11 min-w-0 max-w-full rounded border border-border bg-surface-2 px-3 text-sm text-text";
export const card = "min-w-0 space-y-3 rounded border border-border bg-surface p-4";

const SERVER: Snapshot = { state: emptyState("1970-01-01T00:00:00.000Z", "0".repeat(48)), status: "EMPTY", unsaved: false, error: null, backups: [], readOnly: false };
export function useLocal() {
  const store = browserStore();
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot, () => SERVER);
  return { store, ...snapshot };
}

export const FAILURE_TEXT: Record<FailureKind, string> = {
  OFFLINE: "Offline or unreachable. Local lists still work; nothing from the server is shown.",
  TIMEOUT: "The server did not answer in time. Nothing from the server is shown.",
  DISABLED: "Server-side monitoring is not enabled here. Lists, theses and rules still work in this browser.",
  NOT_ACTIVE: "The monitoring store is not active on the server. Local features still work.",
  KEY_REQUIRED: "This browser has no workspace key; reload the page.",
  REJECTED: "The server rejected that request.",
  NOT_FOUND: "That item no longer exists.",
  CONFLICT: "That item can no longer be changed.",
  UNAVAILABLE: "The monitoring service is unavailable. Nothing from the server is shown.",
  INVALID_RESPONSE: "The server's answer did not match its contract and was discarded.",
};
export const failureText = (error: unknown): string => (error instanceof MonitorApiError ? FAILURE_TEXT[error.kind] : "Unexpected error. Nothing from the server is shown.");

export type Remote<T> = { phase: "idle" | "loading" | "ready" | "error"; data: T | null; error: string | null; at: string | null; refreshing?: boolean; scope?: string };
export function useRemote<T>(format: (error: unknown) => string = failureText): [Remote<T>, (loader: () => Promise<T>, scope?: string) => Promise<T | null>, () => void] {
  const [state, setState] = useState<Remote<T>>({ phase: "idle", data: null, error: null, at: null });
  const sequence = useRef(0);
  const run = useCallback(async (loader: () => Promise<T>, scope = "") => {
    const mine = ++sequence.current;                                           // a slower, older request can never overwrite a newer one
    setState(prev => prev.data && prev.scope === scope ? { ...prev, refreshing: true } : { phase: "loading", data: null, error: null, at: null, scope });          // the SAME question keeps its answer while refreshing (focus survives); a different one never shows the old answer
    try {
      const data = await loader();
      if (mine === sequence.current) setState({ phase: "ready", data, error: null, at: new Date().toISOString(), scope });
      return mine === sequence.current ? data : null;
    } catch (error) {
      if (mine === sequence.current) setState({ phase: "error", data: null, error: format(error), at: null });
      return null;
    }
  }, [format]);
  const clear = useCallback(() => { sequence.current++; setState({ phase: "idle", data: null, error: null, at: null }); }, []);
  return [state, run, clear];
}

export function Section({ id, title, children, hint }: { id: string; title: string; children: ReactNode; hint?: string }) {
  return <section id={id} aria-labelledby={`${id}-h`} className={card}>
    <h2 id={`${id}-h`} tabIndex={-1} className="text-xl font-semibold">{title}</h2>
    {hint && <p className="break-words text-sm text-muted">{hint}</p>}
    {children}
  </section>;
}
/** One persistent polite live region per section: the container exists before its text does, so assistive technology announces the change. */
export const Live = ({ children }: { children?: ReactNode }) => <p role="status" aria-live="polite" className={children ? "break-words text-sm" : "sr-only"}>{children}</p>;
/** A message state whose identical repeats still change the text, so a polite live region announces every repetition. */
export function useMessage(): [string, (value: string) => void] {
  const [text, setText] = useState("");
  const set = useCallback((value: string) => setText(prev => (value !== "" && prev === value ? value + "\u200b" : value)), []);
  return [text, set];
}
export const Status = ({ children, alert = false }: { children: ReactNode; alert?: boolean }) =>
  alert ? <p role="alert" className="break-words rounded border border-warn p-3 text-sm text-warn">{children}</p> : <p role="status" className="break-words text-sm">{children}</p>;
export function Badge({ children }: { children: ReactNode }) { return <span className="inline-block rounded border border-border px-2 py-0.5 text-xs">{children}</span>; }
/** A failed SAVE after the change was applied in memory is still an applied change: say so and let the form clear (never invite a duplicate submit). */
export function applied(result: { ok: boolean; error?: string; detail?: string }): { applied: boolean; saved: boolean } {
  return { applied: result.ok || result.error === "QUOTA_EXCEEDED" || result.error === "STORAGE_UNAVAILABLE", saved: result.ok };
}
export type Access = "CHECKING" | "UNAVAILABLE" | "NEEDS_CONSENT" | "READY";
export const accessText = (a: Access): string => a === "CHECKING" ? "Checking the monitoring service…" : a === "NEEDS_CONSENT" ? "Server features are off. Tick the consent box at the top of the page to load this; until then nothing is sent." : "Server-side monitoring is not available here.";
/** The server accepts at most 20 watchlists and 200 distinct listings per request: send no more, and report what was left out. */
export function capLists(lists: { watchlist_id: string; listing_ids: string[] }[]): { lists: { watchlist_id: string; listing_ids: string[] }[]; omitted: number } {
  const seen = new Set<string>(); let omitted = 0; const out: { watchlist_id: string; listing_ids: string[] }[] = [];
  for (const l of lists) {
    if (out.length >= 20) { omitted += new Set(l.listing_ids).size; continue; }
    const keep: string[] = [];
    for (const id of l.listing_ids) { if (seen.has(id)) { keep.push(id); continue; } if (seen.size >= 200) { omitted++; continue; } seen.add(id); keep.push(id); }
    out.push({ watchlist_id: l.watchlist_id, listing_ids: keep });
  }
  return { lists: out, omitted };
}
export const words = (v: string) => v.replaceAll("_", " ").toLowerCase();
