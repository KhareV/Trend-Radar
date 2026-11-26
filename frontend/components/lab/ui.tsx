"use client";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { LabApiError } from "@/lib/lab/api";
import { CODE_TEXT } from "@/lib/lab/spec";

export const btn = "min-h-11 rounded border border-border bg-surface-2 px-3 text-sm text-text hover:bg-surface disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";
export const primary = `${btn} border-accent`;
export const field = "min-h-11 min-w-0 max-w-full rounded border border-border bg-surface-2 px-3 text-sm text-text focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";
export const card = "min-w-0 space-y-3 rounded border border-border bg-surface p-4";
export const cell = "p-2 align-top";

export const FAILURE: Record<string, string> = {
  OFFLINE: "Offline or unreachable. Nothing can be shown or run until you reconnect.", TIMEOUT: "The server did not answer in time. Check the experiment's state before trying again.",
  DISABLED: "The research laboratory is not enabled for this action on this server. Nothing was changed.", NOT_ACTIVE: "The laboratory or the research archive is not active on the server.", REJECTED: "The server rejected that request.",
  NOT_FOUND: "That item does not exist.", CONFLICT: "That step is not allowed in the experiment's current state.", BUSY: "The laboratory is busy with other runs. Nothing was started; try again shortly.",
  UNAVAILABLE: "The laboratory is unavailable. Nothing is shown.", INVALID_RESPONSE: "The server's answer did not match its contract and was discarded.",
};
export interface Failure { kind: string; code: string | null; text: string }
export function failure(e: unknown): Failure {
  if (e instanceof LabApiError) { const base = FAILURE[e.kind] ?? FAILURE.UNAVAILABLE, extra = e.code ? CODE_TEXT[e.code] : undefined;
    if (e.kind === "DISABLED" && extra && e.code !== "LAB_DISABLED") return { kind: e.kind, code: e.code, text: extra };
    return { kind: e.kind, code: e.code, text: extra ? `${base} ${extra}` : base }; }
  return { kind: "UNAVAILABLE", code: null, text: "Unexpected error. Nothing is shown." };
}

export type Phase = "idle" | "loading" | "ready" | "error";
export interface Remote<T> { phase: Phase; data: T | null; error: Failure | null; at: number }
/** Latest request wins: a new run aborts the previous one, and an answer that is not the newest is ignored. */
export function useLatest<T>(): [Remote<T>, (loader: (signal: AbortSignal) => Promise<T>) => Promise<T | null>, () => void] {
  const [state, setState] = useState<Remote<T>>({ phase: "idle", data: null, error: null, at: 0 });
  const seq = useRef(0), controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  const run = useCallback(async (loader: (signal: AbortSignal) => Promise<T>) => {
    controller.current?.abort(); const mine = ++seq.current, c = new AbortController(); controller.current = c;
    setState(prev => ({ phase: "loading", data: prev.data, error: null, at: prev.at }));
    try { const data = await loader(c.signal); if (mine !== seq.current) return null; setState({ phase: "ready", data, error: null, at: mine }); return data; }
    catch (e) { if (mine !== seq.current || c.signal.aborted) return null; setState({ phase: "error", data: null, error: failure(e), at: mine }); return null; }
  }, []);
  const clear = useCallback(() => { seq.current++; controller.current?.abort(); setState({ phase: "idle", data: null, error: null, at: 0 }); }, []);
  return [state, run, clear];
}
/** A message state whose identical repeats still change the text, so a polite live region announces every repetition. */
export function useMessage(): [string, (v: string) => void] {
  const [t, setT] = useState("");
  const set = useCallback((v: string) => setT(p => (v !== "" && p === v ? v + "​" : v)), []);
  return [t, set];
}
export function Section({ id, title, children, hint }: { id: string; title: string; children: ReactNode; hint?: string }) {
  return <section id={id} className={card}><h2 id={`${id}-h`} tabIndex={-1} className="text-xl font-semibold">{title}</h2>{hint && <p className="break-words text-sm text-muted">{hint}</p>}{children}</section>;
}
/** One persistent polite live region: the container exists before its text does. */
export const Live = ({ children }: { children?: ReactNode }) => <p role="status" aria-live="polite" className={children ? "break-words text-sm" : "sr-only"}>{children}</p>;
export const Alert = ({ children }: { children?: ReactNode }) => <div role="alert" aria-live="assertive" className={children ? "break-words rounded border border-warn p-3 text-sm text-warn" : "sr-only"}>{children}</div>;
export const Note = ({ children, id }: { children: ReactNode; id?: string }) => <p id={id} className="break-words rounded border border-border-strong p-3 text-sm">{children}</p>;
export const Badge = ({ children }: { children: ReactNode }) => <span className="inline-block rounded border border-border-strong px-2 py-0.5 text-xs">{children}</span>;
/** A table that scrolls inside a labelled, focusable region and never widens the page. */
export function Region({ label, children, min = 640 }: { label: string; children: ReactNode; min?: number }) {
  return <div className="relative max-w-full overflow-x-auto rounded border border-border" role="region" aria-label={label} tabIndex={0}><table className="w-full text-left text-sm" style={{ minWidth: min }}>{children}</table></div>;
}
export const Th = ({ children, scope = "col" }: { children?: ReactNode; scope?: "col" | "row" }) => <th scope={scope} className="p-2 align-top font-medium">{children}</th>;

export function TextField({ id, label, value, onChange, error, hint, type = "text", multiline = false, inputMode, maxLength, className = "", disabled = false }: { id: string; label: string; value: string; onChange: (v: string) => void; error?: string; hint?: string; type?: string; multiline?: boolean; inputMode?: "numeric" | "decimal" | "text"; maxLength?: number; className?: string; disabled?: boolean }) {
  const d = [hint ? `${id}-hint` : "", error ? `${id}-err` : ""].filter(Boolean).join(" ") || undefined;
  return <div className={`flex min-w-0 flex-col gap-1 text-sm ${className}`}><label htmlFor={id}>{label}</label>
    {multiline ? <textarea id={id} rows={3} className={`${field} py-2`} value={value} maxLength={maxLength} disabled={disabled} onChange={e => onChange(e.target.value)} aria-describedby={d} aria-invalid={error ? true : undefined} />
      : <input id={id} type={type} inputMode={inputMode} className={field} value={value} maxLength={maxLength} disabled={disabled} onChange={e => onChange(e.target.value)} aria-describedby={d} aria-invalid={error ? true : undefined} />}
    {hint && <p id={`${id}-hint`} className="break-words text-xs text-muted">{hint}</p>}{error && <p id={`${id}-err`} className="break-words text-xs text-warn">{error}</p>}</div>;
}
export function SelectField({ id, label, value, onChange, options, hint, error, disabled = false, className = "" }: { id: string; label: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; hint?: string; error?: string; disabled?: boolean; className?: string }) {
  const d = [hint ? `${id}-hint` : "", error ? `${id}-err` : ""].filter(Boolean).join(" ") || undefined;
  return <div className={`flex min-w-0 flex-col gap-1 text-sm ${className}`}><label htmlFor={id}>{label}</label>
    <select id={id} className={field} value={value} disabled={disabled} onChange={e => onChange(e.target.value)} aria-describedby={d} aria-invalid={error ? true : undefined}>{options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
    {hint && <p id={`${id}-hint`} className="break-words text-xs text-muted">{hint}</p>}{error && <p id={`${id}-err`} className="break-words text-xs text-warn">{error}</p>}</div>;
}
export function Dl({ items }: { items: [string, ReactNode][] }) {
  return <dl className="grid min-w-0 gap-x-4 gap-y-1 text-sm sm:grid-cols-[max-content_1fr]">{items.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>)}</dl>;
}
/** Server text is rendered as a text node only. */
export const Code = ({ children }: { children: ReactNode }) => <code className="break-all font-mono text-xs">{children}</code>;
