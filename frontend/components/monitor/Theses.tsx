"use client";
import { useEffect, useState } from "react";
import { randomId } from "@/lib/monitor/state";
import { EVIDENCE_KINDS, HORIZONS, LIMITS, SOURCE_PREFERENCES, type EvidenceRef, type Thesis } from "@/lib/monitor/types";
import { describe } from "./Rules";
import { Badge, Live, Section, applied, btn, field, useLocal, words, useMessage } from "./ui";

const HORIZON_TEXT: Record<(typeof HORIZONS)[number], string> = { WEEKS_1_4: "1–4 weeks", MONTHS_1_3: "1–3 months", MONTHS_3_12: "3–12 months", OVER_12_MONTHS: "over 12 months" };

/** The owner's own assertions, horizon, evidence and invalidation rules. Everything here — including notes — stays in this browser. */
export default function Theses({ selected, method }: { selected: string; method: { method_id: string | null; scan_run_id: string | null } }) {
  const { store, state, readOnly } = useLocal();
  const list = state.lists[selected] ?? state.lists[state.default_list];
  const [entry, setEntry] = useState(""), [assertions, setAssertions] = useState(""), [horizon, setHorizon] = useState<(typeof HORIZONS)[number]>("MONTHS_3_12"), [pref, setPref] = useState<(typeof SOURCE_PREFERENCES)[number]>("OFFICIAL_ONLY");
  const [refs, setRefs] = useState<EvidenceRef[]>([]), [refKind, setRefKind] = useState<(typeof EVIDENCE_KINDS)[number]>("DOCUMENT"), [refText, setRefText] = useState(""), [rules, setRules] = useState<string[]>([]), [notes, setNotes] = useState(""), [editing, setEditing] = useState<string | null>(null), [message, setMessage] = useMessage();
  const reset = () => { setEditing(null); setEntry(""); setAssertions(""); setNotes(""); setRefs([]); setRules([]); };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { reset(); setMessage(""); }, [list.id]);
  const theses = Object.values(state.theses).filter(t => t.list_id === list.id);
  const available = Object.values(state.rules).filter(r => r.watchlist_id === list.id);
  function save() {
    const target = list.entries.find(e => (e.listing_id ?? e.ticker) === entry);
    const lines = assertions.split("\n").map(l => l.trim()).filter(Boolean);
    if (!target || lines.length === 0) { setMessage("Choose a stock and write at least one assertion."); return; }
    const now = new Date().toISOString(), prior = editing ? state.theses[editing] : null;
    const thesis: Thesis = { thesis_id: prior?.thesis_id ?? randomId("th"), list_id: list.id, listing_id: target.listing_id, ticker: target.ticker, assertions: lines, horizon, evidence_refs: refs, invalidation_rule_ids: rules,
      source_preference: pref, created_at: prior?.created_at ?? now, updated_at: now, method: prior?.method ?? { method_id: method.method_id, scan_run_id: method.scan_run_id, captured_at: now }, notes };
    const r = store.mutate(store.edit.putThesis(thesis)), a = applied(r);
    setMessage(r.ok ? "Thesis saved in this browser." : a.applied ? "Browser storage is unavailable or full: the thesis is on this page only and NOT saved. Download a backup." : `Not saved (${r.detail ?? r.error}).`);
    if (a.applied) reset();
  }
  return <Section id="theses" title="Research theses" hint="Your own reasoning. The method and generation in force when you wrote it are recorded; later data never rewrites it. Assertions, evidence notes and private notes stay in this browser.">
    {list.entries.length === 0 ? <p className="text-sm text-muted">Add a stock to this watchlist to write a thesis about it.</p> :
      <form className="grid min-w-0 gap-3" onSubmit={e => { e.preventDefault(); save(); }}>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Stock<select className={field} value={entry} onChange={e => setEntry(e.target.value)} required><option value="">Choose…</option>{list.entries.map(e => <option key={e.listing_id ?? e.ticker} value={e.listing_id ?? e.ticker}>{e.ticker}{e.identity === "UNRESOLVED" ? " (identity unresolved)" : ` (${e.listing_id})`}</option>)}</select></label>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Assertions, one per line (up to {LIMITS.assertions})<textarea className={`${field} min-h-24`} value={assertions} maxLength={LIMITS.assertions * (LIMITS.assertionChars + 1)} onChange={e => setAssertions(e.target.value)} required /></label>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="flex min-w-0 flex-col gap-1 text-sm">Analytical horizon<select className={field} value={horizon} onChange={e => setHorizon(e.target.value as typeof horizon)}>{HORIZONS.map(h => <option key={h} value={h}>{HORIZON_TEXT[h]}</option>)}</select></label>
          <label className="flex min-w-0 flex-col gap-1 text-sm">Source preference<select className={field} value={pref} onChange={e => setPref(e.target.value as typeof pref)}><option value="OFFICIAL_ONLY">Official sources only</option><option value="ANY_DISCLOSED">Any disclosed source, labelled</option></select></label>
        </div>
        <fieldset className="space-y-2 text-sm"><legend>Evidence references (up to {LIMITS.evidence})</legend>
          <div className="flex flex-wrap items-end gap-2"><label className="flex flex-col gap-1">Kind<select className={field} value={refKind} onChange={e => setRefKind(e.target.value as typeof refKind)}>{EVIDENCE_KINDS.map(k => <option key={k} value={k}>{words(k)}</option>)}</select></label>
            <label className="flex min-w-0 flex-1 flex-col gap-1">Reference<input className={field} value={refText} maxLength={200} onChange={e => setRefText(e.target.value)} placeholder="an alert id, document id or note" /></label>
            <button type="button" className={btn} disabled={!refText.trim() || refs.length >= LIMITS.evidence} onClick={() => { setRefs([...refs, { kind: refKind, ref: refText.trim() }]); setRefText(""); }}>Add reference</button></div>
          {refs.length > 0 && <ul className="space-y-1">{refs.map((r, i) => <li key={i} className="flex flex-wrap items-center gap-2"><Badge>{words(r.kind)}</Badge><span className="break-all">{r.ref}</span><button type="button" className={btn} aria-label={`Remove reference ${r.ref}`} onClick={() => setRefs(refs.filter((_, j) => j !== i))}>Remove</button></li>)}</ul>}</fieldset>
        <fieldset className="space-y-1 text-sm"><legend>Invalidation: this thesis is in doubt when…</legend>
          {available.length === 0 ? <p className="text-muted">Add an alert rule below, then tick it here to make it an invalidation criterion.</p> : available.map(r => <label key={r.rule_id} className="flex min-h-11 items-start gap-2"><input type="checkbox" className="mt-1" checked={rules.includes(r.rule_id)} onChange={e => setRules(e.target.checked ? [...rules, r.rule_id] : rules.filter(x => x !== r.rule_id))} /><span className="break-words">{describe(r)}</span></label>)}</fieldset>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Private notes (never leave this browser)<textarea className={`${field} min-h-20`} value={notes} maxLength={LIMITS.notesChars} onChange={e => setNotes(e.target.value)} /></label>
        <div className="flex flex-wrap gap-2"><button type="submit" className={btn} disabled={readOnly}>{editing ? "Update thesis" : "Save thesis"}</button>{editing && <button type="button" className={btn} onClick={reset}>Cancel edit</button>}</div>
      </form>}
    <Live>{message}</Live>
    {theses.length === 0 ? <p className="text-sm text-muted">No theses for this watchlist yet.</p> : <ul className="space-y-3">{theses.map(t => <li key={t.thesis_id} className="min-w-0 space-y-2 rounded border border-border p-3 text-sm">
      <h3 className="font-semibold">{t.ticker} <Badge>{HORIZON_TEXT[t.horizon]}</Badge> <Badge>{t.source_preference === "OFFICIAL_ONLY" ? "official sources" : "any disclosed source"}</Badge></h3>
      <ul className="list-disc space-y-1 pl-5">{t.assertions.map((a, i) => <li key={i} className="break-words">{a}</li>)}</ul>
      <p className="break-words text-muted">Written {t.created_at}{t.method.method_id ? ` under method ${t.method.method_id}` : ""}{t.method.scan_run_id ? `, generation ${t.method.scan_run_id}` : " (no generation was available)"}. Updated {t.updated_at}.</p>
      {t.invalidation_rule_ids.length > 0 && <p className="break-words">Invalidated if: {t.invalidation_rule_ids.map(id => state.rules[id] ? describe(state.rules[id]) : "a rule that was deleted").join("; ")}.</p>}
      <div className="flex flex-wrap gap-2"><button type="button" className={btn} disabled={readOnly} onClick={() => { setEditing(t.thesis_id); setEntry(t.listing_id ?? t.ticker); setAssertions(t.assertions.join("\n")); setHorizon(t.horizon); setPref(t.source_preference); setRefs(t.evidence_refs); setRules(t.invalidation_rule_ids); setNotes(t.notes); }}>Edit</button>
        <button type="button" className={btn} disabled={readOnly} aria-label={`Delete thesis about ${t.ticker}`} onClick={() => store.mutate(store.edit.deleteThesis(t.thesis_id))}>Delete</button></div></li>)}</ul>}
  </Section>;
}
