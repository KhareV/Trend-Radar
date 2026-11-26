"use client";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { Block, Json } from "@/lib/candidates/api";
import { Region, Th, btn, primary, field } from "../lab/ui";

export const words = (s: string | null | undefined): string => (s ?? "").replaceAll("_", " ").toLowerCase().replace(/^./, c => c.toUpperCase());
export const isBlock = (v: Json | undefined): v is Block => v !== null && v !== undefined && typeof v === "object" && !Array.isArray(v);
export const asNum = (v: Json | undefined): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
export const fx = (v: Json | undefined, digits = 4): string => { const n = asNum(v); return n === null ? "not available" : n.toFixed(digits); };
export const pct = (v: Json | undefined): string => { const n = asNum(v); return n === null ? "not available" : `${(n * 100).toFixed(1)}%`; };
export const textOf = (v: Json | undefined): string => (v === null || v === undefined ? "not available" : typeof v === "boolean" ? (v ? "Yes" : "No") : typeof v === "object" ? JSON.stringify(v) : String(v));

/** The permanent experimental banner. It is rendered by every state of the page, including errors, and is never conditional. */
export function Banner({ synthetic }: { synthetic: boolean }) {
  return <div className="space-y-2" data-testid="experimental-banner">
    <p role="note" className="break-words rounded border-2 border-warn p-3 text-sm font-semibold text-warn">EXPERIMENTAL — not a ranking. Candidate scores never change or blend into the production legacy_v1 score.</p>
    {synthetic && <p className="inline-block rounded border border-warn px-2 py-1 text-xs font-semibold" data-testid="synthetic-label">SYNTHETIC_EXAMPLE</p>}
  </div>;
}
export const Chip = ({ children, tone = "plain" }: { children: ReactNode; tone?: "plain" | "warn" | "bad" }) => <span className={`inline-block rounded border px-2 py-0.5 text-xs ${tone === "warn" ? "border-warn text-warn" : tone === "bad" ? "border-bear text-bear" : "border-border-strong"}`}>{children}</span>;

/** A generic, bounded renderer for server blocks: scalars as text, flat object arrays as tables, everything else as definition lists. No markup is ever interpreted. */
export function Facts({ value, label, depth = 0 }: { value: Json | undefined; label: string; depth?: number }) {
  if (value === null || value === undefined) return <span>not available</span>;
  if (typeof value !== "object") return <span className="break-words">{textOf(value)}</span>;
  if (Array.isArray(value)) {
    if (!value.length) return <span>none reported</span>;
    if (value.every(isBlock)) {
      const rows = value as Block[], keys = [...new Set(rows.flatMap(r => Object.keys(r)))];
      return <Region label={label} min={Math.min(1200, Math.max(360, keys.length * 130))}><caption className="sr-only">{label}</caption><thead><tr>{keys.map(k => <Th key={k}>{words(k)}</Th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i} className="border-t border-border">{keys.map(k => <td className="max-w-lg break-words p-2 align-top" key={k}><Facts value={r[k]} label={`${label} ${i + 1} ${words(k)}`} depth={depth + 1} /></td>)}</tr>)}</tbody></Region>;
    }
    return <ul className="list-disc space-y-1 pl-4">{value.map((v, i) => <li key={i} className="break-words"><Facts value={v} label={`${label} ${i + 1}`} depth={depth + 1} /></li>)}</ul>;
  }
  const entries = Object.entries(value);
  if (!entries.length) return <span>none reported</span>;
  return <dl className="space-y-2 text-sm">{entries.map(([k, v]) => <div key={k} className="min-w-0"><dt className="font-medium text-muted">{words(k)}</dt><dd className="min-w-0 break-words"><Facts value={v} label={`${label} ${words(k)}`} depth={depth + 1} /></dd></div>)}</dl>;
}
/** A caption-bearing key/value grid for short scalar facts. */
export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return <dl className="grid min-w-0 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">{rows.map(([k, v]) => <div key={k} className="min-w-0"><dt className="font-medium text-muted">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>)}</dl>;
}
export const Hash = ({ value }: { value: Json | undefined }) => <code className="break-all text-xs">{typeof value === "string" ? value : "not available"}</code>;
export function Table({ label, head, rows, min = 480 }: { label: string; head: string[]; rows: ReactNode[][]; min?: number }) {
  return <Region label={label} min={min}><caption className="sr-only">{label}</caption><thead><tr>{head.map((h, i) => <Th key={i}>{h}</Th>)}</tr></thead>
    <tbody>{rows.map((r, i) => <tr key={i} className="border-t border-border">{r.map((c, j) => j === 0 ? <Th key={j} scope="row">{c}</Th> : <td key={j} className="break-words p-2 align-top">{c}</td>)}</tr>)}</tbody></Region>;
}
/** Block header: every diagnostic block states its validity, observation window and information cutoff. */
export function BlockHeader({ title, state, reason, window, cutoff }: { title: string; state?: Json; reason?: Json; window?: Json; cutoff?: Json }) {
  const s = typeof state === "string" ? state : "UNAVAILABLE";
  return <header className="space-y-1"><h4 className="font-medium">{title} <Chip tone={s === "AVAILABLE" || s === "VALID" ? "plain" : "warn"}>{words(s)}</Chip></h4>
    <p className="break-words text-xs text-muted">Validity: {words(s)}{typeof reason === "string" ? ` (${words(reason)})` : ""} · Observation window: {Array.isArray(window) ? window.map(textOf).join(" to ") : "not available"} · Information cutoff: {textOf(cutoff)}</p></header>;
}

/** WAI-ARIA tabs with roving tabindex: arrows, Home and End move focus and selection. */
export function Tabs({ tabs, active, onChange, children }: { tabs: { id: string; label: string }[]; active: string; onChange: (id: string) => void; children: ReactNode }) {
  const base = useId().replaceAll(":", ""), refs = useRef<Record<string, HTMLButtonElement | null>>({});
  function key(e: KeyboardEvent, i: number) {
    let next = -1;
    if (e.key === "ArrowRight") next = (i + 1) % tabs.length; else if (e.key === "ArrowLeft") next = (i - 1 + tabs.length) % tabs.length; else if (e.key === "Home") next = 0; else if (e.key === "End") next = tabs.length - 1;
    if (next < 0) return;
    e.preventDefault(); onChange(tabs[next].id); refs.current[tabs[next].id]?.focus();
  }
  return <div className="min-w-0 space-y-3">
    <div role="tablist" aria-label="Candidate model sections" className="flex max-w-full gap-1 overflow-x-auto border-b border-border pb-1">
      {tabs.map((t, i) => <button key={t.id} ref={el => { refs.current[t.id] = el; }} role="tab" type="button" id={`${base}-tab-${t.id}`} aria-selected={active === t.id} aria-controls={`${base}-panel-${t.id}`} tabIndex={active === t.id ? 0 : -1}
        onClick={() => onChange(t.id)} onKeyDown={e => key(e, i)} className={`min-h-11 shrink-0 rounded-t border px-3 text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${active === t.id ? "border-accent bg-surface-2" : "border-border bg-surface"}`}>{t.label}</button>)}
    </div>
    <div role="tabpanel" id={`${base}-panel-${active}`} aria-labelledby={`${base}-tab-${active}`} tabIndex={0} className="min-w-0 space-y-4 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">{children}</div>
  </div>;
}

/** Modal confirmation with a focus trap. Opening moves focus to the first control (the reason box when present, otherwise Cancel); closing returns focus to the opener. */
export function ConfirmDialog({ open, title, children, confirmLabel, withReason, busy, onCancel, onConfirm, opener }: { open: boolean; title: string; children: ReactNode; confirmLabel: string; withReason?: boolean; busy?: boolean; onCancel: () => void; onConfirm: (reason: string) => void; opener: React.RefObject<HTMLElement | null> }) {
  const ref = useRef<HTMLDialogElement>(null), reasonRef = useRef<HTMLInputElement>(null), cancelRef = useRef<HTMLButtonElement>(null), [reason, setReason] = useState(""), uid = useId().replaceAll(":", "");
  useEffect(() => {
    const d = ref.current; if (!d) return;
    if (open && !d.open) { d.showModal(); (withReason ? reasonRef.current : cancelRef.current)?.focus(); }
    if (!open && d.open) { d.close(); setReason(""); opener.current?.focus(); }
  }, [open, withReason, opener]);
  function trap(e: KeyboardEvent) {
    if (e.key !== "Tab") return;
    const f = Array.from(ref.current?.querySelectorAll<HTMLElement>("input:not([disabled]), button:not([disabled])") ?? []); if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); } else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
  const valid = !withReason || /^[\w .,:;()/-]{3,200}$/.test(reason);
  return <dialog ref={ref} aria-labelledby={`${uid}-h`} aria-describedby={`${uid}-d`} onCancel={e => { e.preventDefault(); onCancel(); }} onKeyDown={trap}
    className="max-w-[min(32rem,calc(100vw-2rem))] rounded border border-border-strong bg-surface p-5 text-text backdrop:bg-black/60">
    <h2 id={`${uid}-h`} className="text-lg font-semibold">{title}</h2>
    <div id={`${uid}-d`} className="mt-2 space-y-2 text-sm">{children}</div>
    {withReason && <label className="mt-3 flex flex-col gap-1 text-sm">Reason (3 to 200 letters, digits and basic punctuation)
      <input ref={reasonRef} className={field} value={reason} maxLength={200} aria-invalid={reason.length > 0 && !valid} onChange={e => setReason(e.target.value)} /></label>}
    <div className="mt-4 flex flex-wrap justify-end gap-3"><button ref={cancelRef} type="button" className={btn} onClick={onCancel}>Cancel</button>
      <button type="button" className={primary} disabled={busy || !valid} onClick={() => onConfirm(reason)}>{confirmLabel}</button></div>
  </dialog>;
}
