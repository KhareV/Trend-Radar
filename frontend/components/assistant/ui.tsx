"use client";
import type { MouseEvent, ReactNode } from "react";

export const btn = "min-h-11 rounded border border-border bg-surface-2 px-3 text-sm text-text hover:bg-surface disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";
export const primary = `${btn} border-accent`;
export const field = "min-h-11 min-w-0 max-w-full rounded border border-border bg-surface-2 px-3 text-sm text-text focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent aria-[invalid=true]:border-warn";
export const card = "min-w-0 space-y-3 rounded border border-border bg-surface p-4";

export function Section({ id, title, children, hint, headingLevel = 2 }: { id: string; title: string; children: ReactNode; hint?: string; headingLevel?: 2 | 3 }) {
  const H = headingLevel === 2 ? "h2" : "h3";
  return <section id={id} aria-labelledby={`${id}-h`} className={card}><H id={`${id}-h`} tabIndex={-1} className={headingLevel === 2 ? "text-xl font-semibold" : "text-lg font-semibold"}>{title}</H>{hint && <p className="break-words text-sm text-muted">{hint}</p>}{children}</section>;
}
/** Persistent polite live region: the container exists before its text does. */
export const Live = ({ children }: { children?: ReactNode }) => <p role="status" aria-live="polite" aria-atomic="true" data-testid="live-status" className={children ? "break-words text-sm" : "sr-only"}>{children}</p>;
export const Alert = ({ children, id }: { children?: ReactNode; id?: string }) => <div id={id} role="alert" aria-live="assertive" tabIndex={-1} className={children ? "break-words rounded border border-warn p-3 text-sm text-warn" : "sr-only"}>{children}</div>;
export const Note = ({ children, testId }: { children: ReactNode; testId?: string }) => <p data-testid={testId} className="break-words rounded border border-border-strong p-3 text-sm">{children}</p>;
export const Chip = ({ children, tone = "plain", testId }: { children: ReactNode; tone?: "plain" | "warn" | "bad"; testId?: string }) =>
  <span data-testid={testId} className={`inline-block max-w-full break-words rounded border px-2 py-0.5 text-xs ${tone === "warn" ? "border-warn text-warn" : tone === "bad" ? "border-bear text-bear" : "border-border-strong"}`}>{children}</span>;
export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return <dl className="grid min-w-0 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">{rows.map(([k, v]) => <div key={k} className="min-w-0"><dt className="font-medium text-muted">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>)}</dl>;
}
export const Mono = ({ children }: { children: ReactNode }) => <code className="break-all text-xs">{children}</code>;
/** A UTC instant rendered as plain text, with the original ISO string preserved in the title-free visible value. */
export const Utc = ({ value }: { value: string | null | undefined }) => (value ? <time dateTime={value} className="break-words">{value}</time> : <span>not provided</span>);

/** In-page jump to a validated element id. Keyboard users get focus on the target; the URL and the Next router are untouched. Only ids built by this app (anchors) are ever passed. */
export function Jump({ to, children, label }: { to: string; children: ReactNode; label?: string }) {
  const go = (e: MouseEvent<HTMLAnchorElement>) => {
    e.preventDefault();
    const el = document.getElementById(to);
    if (el) { el.focus({ preventScroll: true }); el.scrollIntoView({ block: "center" }); }
  };
  return <a href={`#${to}`} onClick={go} aria-label={label} className="min-h-6 break-words text-accent underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">{children}</a>;
}
