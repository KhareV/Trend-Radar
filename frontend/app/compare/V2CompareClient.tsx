"use client";

import PersonalCompare from "@/components/v2/PersonalCompare";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createResolver } from "@/lib/v2/resolver";
import { RIGHTS_KEY, type CompleteGeneration, type ResolverResult } from "@/lib/v2/contracts";
import { COMPARE_WINDOWS, MAX_COMPARE, MIN_COMPARE, comparisonNotices, noticeSuffix, type ComparisonResult } from "@/lib/v2/evidence";
import { clip } from "@/lib/v2/reasons";
import { useReportProvenance } from "@/components/ProvenanceRibbon";
import ComparisonView from "@/components/v2/ComparisonView";
import ResearchComparison from "@/components/v2/ResearchComparison";

const LABELS = { LIVE: "Live API · synthetic fixtures", STALE_CACHE: "Offline · verified cached generation", STATIC_SNAPSHOT: "Offline · verified static snapshot", PARTIAL: "Partial generation · data withheld", NO_DATA: "Data unavailable", RIGHTS_BLOCKED: "Data rights blocked" };
const DATALIST_LIMIT = 400;
const RESEARCH_ENABLED = process.env.NEXT_PUBLIC_TR_V2_RESEARCH === "1";

export default function V2CompareClient({ snapshotGeneration = null }: { snapshotGeneration?: CompleteGeneration | null }) {
  const resolver = useMemo(() => createResolver({ snapshotGeneration }), [snapshotGeneration]);
  const [result, setResult] = useState<ResolverResult | null>(null);
  const [ids, setIds] = useState<string[]>([]);
  const [sessions, setSessions] = useState<number>(126);
  const [draft, setDraft] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const [urlRead, setUrlRead] = useState(false);
  const [shown, setShown] = useState<{ key: string; value: ComparisonResult } | null>(null);
  const [busy, setBusy] = useState(false);
  const [researchStatus, setResearchStatus] = useState<{ key: string; text: string } | null>(null);
  const generationRequest = useRef(0), comparisonRequest = useRef(0), input = useRef<HTMLInputElement>(null), timer = useRef<number | undefined>(undefined);
  const report = useReportProvenance();

  // One persistent polite status region. Setting it to "" first makes a repeated identical message announce again.
  const say = useCallback((text: string) => { window.clearTimeout(timer.current); setAnnouncement(""); timer.current = window.setTimeout(() => setAnnouncement(text), 40); }, []);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const fromUrl = (params.get("ids") ?? "").split(",").map(value => value.trim()).filter(Boolean);
    setIds([...new Set(fromUrl)].slice(0, MAX_COMPARE));
    const wanted = Number(params.get("sessions"));
    if ((COMPARE_WINDOWS as readonly number[]).includes(wanted)) setSessions(wanted);
    setUrlRead(true);
  }, []);
  useEffect(() => {
    // Keep the address shareable (listing IDs only; no market data). Never write before the address was read,
    // or the initial empty state would erase the very selection being restored.
    if (!urlRead) return;
    const params = new URLSearchParams(); if (ids.length) params.set("ids", ids.join(",")); params.set("sessions", String(sessions));
    window.history.replaceState(null, "", `?${params}`);
  }, [ids, sessions, urlRead]);
  const blocked = useCallback((reason: string) => {
    generationRequest.current++; comparisonRequest.current++; setBusy(false); setShown(null);
    say(`Data rights blocked. ${reason}`);
    setResult({ mode: "RIGHTS_BLOCKED", generation: null, as_of: null, source_fetched_at: null, manifest_verified: false, quality_reasons: [reason], scan_run_id: null });
  }, [say]);
  const refresh = useCallback(async () => {
    const mine = ++generationRequest.current; comparisonRequest.current++; setBusy(true); setShown(null);
    try { const next = await resolver.resolveLeaderboard(); if (generationRequest.current === mine) setResult(next); }
    catch (error) {
      if (generationRequest.current === mine) setResult({ mode: "NO_DATA", generation: null, as_of: null, source_fetched_at: null, manifest_verified: false, quality_reasons: [error instanceof Error ? error.message : "Unexpected failure while loading"], scan_run_id: null });
    }
    finally { if (generationRequest.current === mine) setBusy(false); }
  }, [resolver]);
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => { if (result && !result.generation) say(`${LABELS[result.mode]}. ${result.quality_reasons.join(" · ")}`); }, [result, say]);
  useEffect(() => {
    const onStorage = (event: StorageEvent) => { if (event.key === RIGHTS_KEY && event.newValue != null) { resolver.acknowledgeRevocation(); blocked("Data rights were revoked in another tab; a successful live validation is required."); } };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [blocked, resolver]);

  const generation = result?.generation ?? null;
  const rows = generation?.envelope.data.items ?? [];
  useEffect(() => {
    // Every change of selection, window or generation invalidates whatever request is in flight.
    const mine = ++comparisonRequest.current, current = generationRequest.current;
    if (!generation || ids.length < MIN_COMPARE || generation.envelope.rights_mode === "OWNER_PERSONAL_LOCAL") { setShown(null); setBusy(false); return; }     // the owner's saved scan is compared locally (PersonalCompare)
    const key = `${ids.join(",")}|${sessions}`;
    setBusy(true);
    void resolver.resolveComparison(generation, ids, sessions).then(value => {
      if (comparisonRequest.current !== mine || generationRequest.current !== current) return;   // a newer selection or generation owns the screen
      if (value.mode === "RIGHTS_BLOCKED") { blocked("Generation rights were revoked. Retry requires successful live validation."); return; }
      setShown({ key, value });
      say(value.comparison ? `Comparison ready: ${value.comparison.data.listings.length} listings, ${value.comparison.data.aligned_period.state === "AVAILABLE" ? `${value.comparison.data.aligned_period.sessions} common sessions` : "no aligned period"}.` : "Comparison unavailable.");
    }).catch(error => {
      if (comparisonRequest.current === mine) { setShown({ key, value: { mode: "NO_DATA", comparison: null, reason: error instanceof Error ? error.message : "Unexpected failure" } }); say("Comparison unavailable."); }
    }).finally(() => { if (comparisonRequest.current === mine) setBusy(false); });
  }, [generation, ids, sessions, resolver, blocked, say]);

  const comparison = shown && shown.key === `${ids.join(",")}|${sessions}` ? shown.value : null;   // never show a result for a different selection
  const researchKey = JSON.stringify([generation?.envelope.scan_run_id, generation?.envelope.manifest_sha256, ids, result?.mode]);
  const reportResearch = useCallback((text: string) => setResearchStatus({ key: researchKey, text }), [researchKey]);
  useEffect(() => {
    const text = !result ? "Checking…" : !generation ? (result.mode === "RIGHTS_BLOCKED" ? "Blocked — data rights" : "Not requested — no verified generation")
      : ids.length < MIN_COMPARE ? `Not requested — select at least ${MIN_COMPARE} listings`
      : !comparison ? (busy ? "Checking…" : "Unavailable")
      : comparison.mode === "LIVE" ? `Live · synthetic fixture${comparison.comparison ? noticeSuffix(comparisonNotices(comparison.comparison.data)) : ""}`
      : comparison.mode === "STALE_CACHE" ? `Offline cached copy — not current${comparison.comparison ? noticeSuffix(comparisonNotices(comparison.comparison.data)) : ""}`
      : `Unavailable${comparison.reason ? ` — ${clip(comparison.reason)}` : ""}`;
    const research = RESEARCH_ENABLED && generation && ids.length >= MIN_COMPARE ? ` · Company research: ${researchStatus?.key === researchKey ? researchStatus.text : "Checking…"}` : "";
    report(result, { label: "Comparison", text: text + research });
  }, [report, result, generation, ids.length, comparison, busy, researchKey, researchStatus]);
  const name = (id: string) => rows.find(row => row.listing_id === id)?.ticker ?? id;
  function add() {
    const text = draft.trim(); if (!text) { say("Enter a ticker or listing ID."); return; }
    const target = text.replace(/[A-Z]/g, letter => String.fromCharCode(letter.charCodeAt(0) + 32));
    const matches = rows.filter(row => row.listing_id === text || row.ticker.replace(/[A-Z]/g, letter => String.fromCharCode(letter.charCodeAt(0) + 32)) === target);
    if (matches.length !== 1) { say(matches.length ? `“${text}” matches ${matches.length} listings; enter the exact listing ID.` : `“${text}” is not in this generation.`); return; }
    const id = matches[0].listing_id;
    if (ids.includes(id)) say(`${matches[0].ticker} is already selected.`);
    else if (ids.length >= MAX_COMPARE) say(`At most ${MAX_COMPARE} listings can be compared. Remove one to add ${matches[0].ticker}.`);
    else { setIds([...ids, id]); say(`${matches[0].ticker} added. ${ids.length + 1} listings selected.`); setDraft(""); }
  }
  function remove(id: string) {
    setIds(ids.filter(value => value !== id));
    say(`${name(id)} removed. ${ids.length - 1} listings selected.`);
    input.current?.focus();     // the removed button disappears; keyboard focus moves to the field that adds listings
  }
  const control = "min-h-11 rounded border border-control bg-surface px-2";

  return <div className="space-y-5">
    <div><h1 className="text-2xl font-semibold">Compare {MIN_COMPARE}–{MAX_COMPARE} listings</h1><p className="mt-1 text-sm text-muted">One pinned generation, one price basis, one aligned period. Descriptive evidence only.</p></div>
    <p role="status" aria-live="polite" className="min-h-5 text-sm">{announcement}</p>
    {!result ? <p>Checking generation…</p> : null}
    {result && !generation ? <div className="break-words rounded border border-border bg-surface p-4 text-sm"><p className="font-semibold">{LABELS[result.mode]}</p><p>{result.quality_reasons.join(" · ")}</p>
      <button type="button" aria-disabled={busy} onClick={() => { if (busy) say("Already checking the live source."); else void refresh(); }} className="mt-2 min-h-11 rounded border border-control px-4 py-2">{busy ? "Checking…" : "Retry live source"}</button></div> : null}
    {generation ? <>
      <div className="break-words rounded border border-border bg-surface-2 p-3 text-sm"><p className="font-semibold">{generation.envelope.rights_mode === "OWNER_PERSONAL_LOCAL" && result!.mode === "LIVE" ? "Local API · your saved scan (real data, personal local use)" : LABELS[result!.mode]}</p><p>Session {generation.envelope.as_of_session_date} · generation {generation.envelope.scan_run_id} · {generation.envelope.quality.eligible_count} eligible listings</p></div>
      <form className="flex flex-wrap items-end gap-3" onSubmit={event => { event.preventDefault(); add(); }}>
        <label className="text-sm">Add a listing<input ref={input} list="compare-options" value={draft} onChange={event => setDraft(event.target.value)} autoComplete="off" spellCheck={false} placeholder="Ticker or listing ID" className={`ml-2 min-w-0 ${control}`} /></label>
        <datalist id="compare-options">{rows.slice(0, DATALIST_LIMIT).map(row => <option key={row.listing_id} value={row.listing_id}>{row.ticker}</option>)}</datalist>
        <button type="submit" className="min-h-11 rounded border border-control px-4">Add</button>
        <label className="text-sm">Window<select value={sessions} onChange={event => setSessions(Number(event.target.value))} className={`ml-2 ${control}`}>{COMPARE_WINDOWS.map(value => <option key={value} value={value}>{value} sessions</option>)}</select></label>
      </form>
      {rows.length > DATALIST_LIMIT ? <p className="text-xs text-muted">Suggestions list the first {DATALIST_LIMIT} of {rows.length} listings; type any ticker or listing ID in full.</p> : null}
      <ul aria-label="Selected listings" className="flex flex-wrap gap-2">{ids.map(id => <li key={id} className="flex items-center gap-2 rounded border border-border px-3 py-1 text-sm"><span className="break-all">{name(id)}</span><button type="button" onClick={() => remove(id)} aria-label={`Remove ${name(id)}`} className="inline-flex min-h-11 min-w-11 items-center justify-center text-accent">✕</button></li>)}</ul>
      {ids.length < MIN_COMPARE ? <p className="rounded border border-dashed border-border p-4 text-sm">Select at least {MIN_COMPARE} listings (up to {MAX_COMPARE}) to compare.</p> : null}
      {ids.length >= MIN_COMPARE && generation.envelope.rights_mode === "OWNER_PERSONAL_LOCAL" ? <PersonalCompare rows={ids.map(id => rows.find(r => r.listing_id === id)).filter((r): r is NonNullable<typeof r> => !!r)} sessions={sessions} /> : null}
      {ids.length >= MIN_COMPARE && generation.envelope.rights_mode !== "OWNER_PERSONAL_LOCAL" && !comparison ? <p>{busy ? "Loading comparison…" : "Comparison unavailable."}</p> : null}
      {comparison?.mode === "NO_DATA" ? <p className="rounded border border-warn/60 p-3 text-sm text-warn">Comparison evidence is unavailable: {comparison.reason}. Nothing is estimated from the leaderboard.</p> : null}
      {comparison?.comparison ? <>{comparison.mode === "STALE_CACHE" ? <p className="rounded border border-warn/60 p-3 text-sm text-warn">Offline · verified cached comparison (not current): {comparison.reason}</p> : null}<ComparisonView envelope={comparison.comparison} /></> : null}
      {RESEARCH_ENABLED && ids.length >= MIN_COMPARE ? <ResearchComparison generation={generation} mode={result!.mode} ids={ids} resolver={resolver} onBlocked={blocked} onStatus={reportResearch} /> : null}
    </> : null}
  </div>;
}
