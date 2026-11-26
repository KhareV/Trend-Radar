"use client";
import Link from "next/link";
import type { Json, Block } from "@/lib/event-study/api";
import { Chart } from "../lab/Charts";
import { Region, Th, field, btn } from "../lab/ui";
export const words = (s: string) => s.toLowerCase().replaceAll("_", " ").replace(/^./, x => x.toUpperCase());
export const block = (v: Json | undefined): Block | null => v && typeof v === "object" && !Array.isArray(v) ? v : null;
export function Data({ value, label }: { value: Json | undefined; label: string }) {
  if (value === null || value === undefined) return <span>Unavailable / not yet evaluated</span>;
  if (typeof value !== "object") return <span className="break-words">{typeof value === "boolean" ? value ? "Yes" : "No" : String(value)}</span>;
  if (Array.isArray(value)) {
    if (!value.length) return <span>None reported</span>;
    const rows = value.map(v => block(v));
    if (rows.every((r): r is Block => r !== null)) {
      const keys = [...new Set(rows.flatMap(r => Object.keys(r)))];
      return <Region label={label} min={Math.min(1200, Math.max(400, keys.length * 130))}><caption className="sr-only">{label}</caption><thead><tr>{keys.map(k => <Th key={k}>{words(k)}</Th>)}</tr></thead><tbody>{rows.map((r, i) => <tr key={i} className="border-t border-border">{keys.map(k => <td className="max-w-lg p-2 align-top" key={k}><Data value={r[k]} label={`${label} ${i + 1} ${words(k)}`} /></td>)}</tr>)}</tbody></Region>;
    }
    return <ul className="list-disc space-y-1 pl-4">{value.map((v, i) => <li key={i}><Data value={v} label={`${label} ${i + 1}`} /></li>)}</ul>;
  }
  return <dl className="space-y-2 text-sm">{Object.entries(value).map(([k, v]) => <div key={k} className="min-w-0"><dt className="font-medium text-muted">{words(k)}</dt><dd className="min-w-0 break-words"><Data value={v} label={`${label} ${words(k)}`} /></dd></div>)}</dl>;
}
/** Every preregistration field is editable using native controls. Arrays of candidates retain their typed structure. */
export function SpecEditor({ value, onChange, path = "spec", disabled = false }: { value: Json; onChange: (v: Json) => void; path?: string; disabled?: boolean }) {
  if (path === "spec" && value && !Array.isArray(value) && typeof value === "object") {
    const core = ["title", "hypothesis", "research_family", "event_types", "archive_as_of", "cohort_as_of", "universe_id", "benchmark_id"];
    const basic = Object.fromEntries(Object.entries(value).filter(([k]) => core.includes(k)));
    const advanced = Object.fromEntries(Object.entries(value).filter(([k]) => !core.includes(k) && k !== "spec_version"));
    return <div className="space-y-4"><SpecEditor value={basic} path="spec.cohort" disabled={disabled} onChange={v => onChange({ ...value, ...block(v) })} /><details className="rounded border border-border p-3"><summary className="min-h-11 cursor-pointer py-2 font-medium">Method, session windows, exclusions and uncertainty settings</summary><p className="mb-3 text-sm text-muted">Review the estimation gap, confounder policy, chronological split, matched controls and uncertainty domain before locking. These settings are included in the registered specification.</p><SpecEditor value={advanced} path="spec.settings" disabled={disabled} onChange={v => onChange({ ...value, ...block(v) })} /></details></div>;
  }
  if (Array.isArray(value)) return <fieldset className="min-w-0 space-y-2 rounded border border-border p-3" disabled={disabled}><legend>{words(path.split(".").at(-1) ?? path)}</legend>{value.length ? value.map((v, i) => <div key={i} className="min-w-0 space-y-2 rounded border border-border p-2"><SpecEditor path={`${path}.${i}`} value={v} onChange={n => onChange(value.map((old, j) => i === j ? n : old))} disabled={disabled} /><button type="button" className={btn} disabled={disabled || (value.length === 1 && /parameter_candidates|event_types|verification_states/.test(path))} onClick={() => onChange(value.filter((_, j) => j !== i))}>Remove {words(path.split(".").at(-1) ?? path)} {i + 1}</button></div>) : <p className="text-sm">No filters selected: all sources remain eligible.</p>}<button type="button" className={btn} disabled={disabled || value.length >= 30} onClick={() => onChange([...value, value.at(-1) ?? ""])}>Add {words(path.split(".").at(-1) ?? path)}</button></fieldset>;
  if (value && typeof value === "object") return <div className="grid min-w-0 gap-3 sm:grid-cols-2">{Object.entries(value).filter(([k]) => k !== "spec_version").map(([k, v]) => <div key={k} className={v && typeof v === "object" ? "min-w-0 sm:col-span-2" : "min-w-0"}><SpecEditor value={v} path={`${path}.${k}`} disabled={disabled} onChange={n => onChange({ ...value, [k]: n })} /></div>)}</div>;
  const part = path.split(".").at(-1) ?? path, name = /^\d+$/.test(part) ? `${words(path.split(".").at(-2) ?? "Item")} ${Number(part) + 1}` : words(part), enums: Record<string, string[]> = { convention: ["NEXT_OPEN", "NEXT_CLOSE"], confounder_policy: ["LABEL", "EXCLUDE"], method: path.includes("uncertainty") ? ["GAP_BATCH_STUDENT_T"] : ["MARKET_ADJUSTED", "MARKET_MODEL", "SECTOR_ADJUSTED"], domain: ["UNVERIFIED"], mode: ["ROLLING", "EXPANDING"] };
  const options = enums[path.split(".").at(-1) ?? ""];
  return <label className="flex min-w-0 flex-col gap-1 text-sm" htmlFor={path}>{name}{options ? <select id={path} className={field} disabled={disabled} value={String(value)} onChange={e => onChange(e.target.value)}>{options.map(v => <option key={v}>{v}</option>)}</select> : <input id={path} className={field} disabled={disabled} type={typeof value === "number" ? "number" : "text"} step={typeof value === "number" ? "any" : undefined} maxLength={4000} value={value === null ? "" : String(value)} onChange={e => onChange(typeof value === "number" ? e.target.value === "" ? null : Number(e.target.value) : e.target.value || (value === null ? null : ""))} />}</label>;
}
export function EventCharts({ report, label }: { report: Block; label: string }) {
  const events = Array.isArray(report.events) ? report.events : [];
  return <div className="space-y-4">{events.map((v, i) => { const e = block(v); if (!e) return null; const rows = Array.isArray(e.rows) ? e.rows.map(block).filter((r): r is Block => !!r) : []; 
    const n = (r: Block, keys: string[]) => { for (const k of keys) if (typeof r[k] === "number") return r[k] as number; return null; };
    return <div key={i} className="space-y-2">{e.state !== "AVAILABLE" && <p className="text-sm text-warn">Event {String(e.event_id)} · issuer {String(e.issuer_id ?? "unavailable")} · {words(String(e.state ?? "UNAVAILABLE"))}: full-window CAR is unavailable. Inspect coverage and exclusions; missing observations are undefined.</p>}{rows.length > 0 && <Chart title={`${label} event ${String(e.event_id ?? i + 1)}, issuer ${String(e.issuer_id ?? "unavailable")}, listing ${String(e.listing_id ?? "unavailable")} AR and CAR`} summary="Returns shown in percent at relative session offsets. Descriptive association does not establish causation. Complete observations and dates follow." fmt={v => `${(v * 100).toFixed(3)}%`} labels={rows.map((r, j) => String(r.offset ?? r.relative_session ?? r.event_time ?? r.session_date ?? r.session ?? j))} zero series={[{ name: "Abnormal return", values: rows.map(r => n(r, ["ar", "abnormal_return"])) }, { name: "Cumulative abnormal return", values: rows.map(r => n(r, ["car", "cumulative_abnormal_return"])) }]} />}</div>;
  })}</div>;
}
export function EvidenceLinks({ cohort }: { cohort: Block | null }) {
  const events = Array.isArray(cohort?.events) ? cohort.events : [];
  return <ul className="space-y-3 text-sm">{events.map((v, i) => { const e = block(v); if (!e || typeof e.issuer_id !== "string" || typeof e.listing_id !== "string" || !/^[A-Za-z0-9:_-]{1,100}$/.test(e.listing_id)) return null;
    const evidence = block(e.primary_evidence), claims = Array.isArray(evidence?.claims) ? evidence.claims : [];
    return <li key={i} className="rounded border border-border p-3"><Link className="text-accent underline" href={`/stock/${encodeURIComponent(String(e.listing_id))}`}>Issuer {e.issuer_id}, event {String(e.event_id ?? "unavailable")}</Link><details><summary className="min-h-11 cursor-pointer py-2 text-accent">Inspect primary evidence for event {String(e.event_id ?? i + 1)}</summary><p className="break-all text-xs">Document {String(evidence?.document_id ?? "unavailable")} · hash {String(evidence?.document_hash ?? "unavailable")}</p>{claims.map((v, j) => { const c = block(v); return <div key={j} className="mt-2 space-y-1"><p className="break-all text-xs">Claim {String(c?.claim_id ?? "unavailable")} · span {String(c?.span_start ?? "unavailable")}–{String(c?.span_end ?? "unavailable")}</p>{c?.evidence_valid === true && typeof c.passage === "string" ? <blockquote dir="auto" className="border-l-2 border-border pl-3">{c.passage}</blockquote> : <p>Passage unavailable under current evidence and rights checks.</p>}</div>; })}</details></li>;
  })}</ul>;
}
