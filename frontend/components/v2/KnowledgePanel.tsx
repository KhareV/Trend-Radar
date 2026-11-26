"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { EVENT_LABEL, LINK_LABEL, VALUE_LABEL, VERIFICATION_LABEL, groupDigits, parseEvents, parseFacts, parseHistory, type EventRow, type FactRevision } from "@/lib/v2/knowledge";

type HistoryState = { revisions: FactRevision[]; withheld: number } | "loading" | "failed";

const BASE = typeof window === "undefined" ? `${process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000"}/api/v2` : "/api/v2";
type Failure = { kind: "DISABLED" | "UNAVAILABLE" | "REJECTED" | "OFFLINE" | "INVALID"; code?: string };
class KnowledgeFailure extends Error { constructor(readonly failure: Failure) { super(failure.kind); } }

async function get(path: string): Promise<unknown> {
  let response: Response;
  try { response = await fetch(`${BASE}${path}`, { cache: "no-store", signal: AbortSignal.timeout(4000) }); } catch { throw new KnowledgeFailure({ kind: "OFFLINE" }); }
  if (!response.ok) {
    const body: { detail?: { code?: unknown } } | null = await response.json().catch(() => null);
    const code = typeof body?.detail?.code === "string" ? body.detail.code : undefined;
    throw new KnowledgeFailure({ kind: response.status === 403 ? "DISABLED" : response.status === 404 || response.status === 422 ? "REJECTED" : "UNAVAILABLE", code });
  }
  return response.json();
}
const failureOf = (error: unknown): Failure => error instanceof KnowledgeFailure ? error.failure : { kind: "INVALID" };
const MESSAGE: Record<Failure["kind"], string> = {
  DISABLED: "Financial facts and events are disabled on this server (default-deny). Nothing is shown.",
  UNAVAILABLE: "The facts and events store is unavailable. Nothing is shown.",
  REJECTED: "The server rejected the request. Nothing is shown.",
  OFFLINE: "The server cannot be reached, and nothing is read from a browser cache.",
  INVALID: "The response failed validation and was discarded. Nothing is shown.",
};
const describe = (failure: Failure) => `${MESSAGE[failure.kind]}${failure.code ? ` (${failure.code})` : ""}`;
const when = (value: string | null, none: string) => (value ? `${value.replace("T", " ").replace(/\.\d+/, "").replace(/\+00:00$|Z$/, "")} UTC` : none);
const scaleWord = (scale: string | null) => (scale ? scale.toLowerCase() : "");

function Badge({ children, tone }: { children: React.ReactNode; tone: "ok" | "warn" | "neutral" }) {
  const cls = tone === "ok" ? "border-bull/60 text-bull" : tone === "warn" ? "border-warn/70 text-warn" : "border-border text-text-dim";
  return <span className={`inline-flex min-h-6 items-center rounded-md border px-2 text-xs font-medium ${cls}`}>{children}</span>;
}

function Amount({ fact }: { fact: FactRevision }) {
  if (fact.value_reported === null || fact.value_base === null) return <span>{VALUE_LABEL[fact.value_state]}</span>;
  const ratio = fact.currency === null;
  return <span>{groupDigits(fact.value_reported)}{ratio ? " (as reported)" : ` ${scaleWord(fact.scale)} ${fact.currency}`}{!ratio && fact.scale !== "UNITS" ? <span className="block text-muted">= {groupDigits(fact.value_base)} {fact.currency}</span> : null}
    {fact.value_reported === "0" ? <span className="block text-muted">a reported zero</span> : null}</span>;
}

function FactRow({ fact, history, onHistory, asKnown }: { fact: FactRevision; history: HistoryState | undefined; onHistory: (id: string, retry?: boolean) => void; asKnown: string }) {
  return <li className="rounded-xl border border-border bg-surface p-4 shadow-card">
    <h4 className="break-words text-base font-semibold text-text">{fact.concept_label}</h4>
    <p className="mt-1 break-words text-sm text-muted">Company: <span className="font-mono">{fact.issuer_id}</span></p>
    <p className="mt-1 flex flex-wrap items-center gap-2 text-sm">
      <Badge tone={fact.value_state === "REPORTED" ? "ok" : "neutral"}>{VALUE_LABEL[fact.value_state]}</Badge>
      <Badge tone="neutral">{fact.consolidation.toLowerCase()}</Badge><Badge tone="neutral">{fact.audit_status === "NOT_STATED" ? "audit status not stated" : fact.audit_status.toLowerCase().replace("_", " ")}</Badge>
      <Badge tone={fact.revision_no > 1 ? "warn" : "neutral"}>revision {fact.revision_no}</Badge>{!fact.pit_eligible && <Badge tone="warn">not point-in-time eligible</Badge>}
    </p>
    <p className="mt-2 break-words text-lg text-text"><Amount fact={fact} /></p>
    <dl className="mt-2 grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-2 text-sm">
      <div><dt className="font-medium text-muted">Period</dt><dd>{fact.period_start === fact.period_end ? `at ${fact.period_end}` : `${fact.period_start} to ${fact.period_end}`} ({fact.period_type.toLowerCase().replace("_", " ")})</dd></div>
      <div><dt className="font-medium text-muted">First known to this system</dt><dd>{when(fact.first_known_at, "")}</dd></div>
      <div><dt className="font-medium text-muted">Filing published</dt><dd>{when(fact.filing_published_at, "Not stated by the source")}</dd></div>
      <div><dt className="font-medium text-muted">Source label</dt><dd className="break-words">{fact.raw_label ?? "—"}</dd></div>
    </dl>
    {fact.derivation === "DERIVED" && <p className="mt-2 text-sm text-muted">Derived from: {fact.derivation_inputs.map(([name, value]) => `${name.replaceAll("_", " ")} = ${groupDigits(value)}`).join("; ")} (rupee base units).</p>}
    <details className="mt-2"><summary className="min-h-11 cursor-pointer py-2 text-sm text-accent">Evidence in the source document</summary>
      <p className="break-words rounded-md bg-surface-2 p-3 text-sm text-text-dim"><span className="sr-only">Passage (plain text): </span>{fact.evidence.passage}</p>
      <p className="mt-1 break-all text-sm text-muted">Document <span className="font-mono">{fact.evidence.source_item_id}</span> revision {fact.evidence.document_revision}, characters {fact.evidence.span_start}–{fact.evidence.span_end}, fingerprint <span className="font-mono">{fact.evidence.span_digest.slice(0, 16)}</span>.</p></details>
    <details className="mt-1" onToggle={event => { if ((event.currentTarget as HTMLDetailsElement).open) onHistory(fact.fact_id); }}>
      <summary className="min-h-11 cursor-pointer py-2 text-sm text-accent">Revision history as known at {when(asKnown, "now")}</summary>
      {history === "loading" || history === undefined ? <p className="text-sm text-muted">Loading history…</p> : history === "failed" ? <p role="alert" className="text-sm text-warn">The history could not be loaded.</p> : <>
        {history.withheld > 0 && <p className="text-sm text-warn">{history.withheld} earlier revision{history.withheld === 1 ? " is" : "s are"} withheld because the evidence is not currently accessible.</p>}
        {history.revisions.length === 0 ? <p className="text-sm text-muted">No accessible revisions can be shown.</p> :
          <ol className="list-decimal space-y-1 pl-5 text-sm">{history.revisions.map(r => <li key={r.revision_id} className="break-words">Revision {r.revision_no}: <Amount fact={r} /> — known {when(r.first_known_at, "")}{r.latest_known ? " (latest known)" : ""}{r.withdrawn_at ? ` — withdrawn by a correction ${when(r.withdrawn_at, "")}` : ""}</li>)}</ol>}</>}
      <button type="button" aria-disabled={history === "loading" || history === undefined} onClick={() => { if (history !== "loading" && history !== undefined) onHistory(fact.fact_id, true); }} className="min-h-11 rounded border border-border px-3 text-sm text-accent">{history === "failed" ? "Retry history" : "Refresh history"}</button>
    </details>
  </li>;
}

function EventItem({ event }: { event: EventRow }) {
  return <li className="rounded-xl border border-border bg-surface p-4 shadow-card">
    <h4 className="break-words text-base font-semibold capitalize text-text">{EVENT_LABEL(event.event_type)}</h4>
    <p className="mt-1 flex flex-wrap items-center gap-2 text-sm">
      <Badge tone={event.status === "ACTIVE" ? "ok" : "warn"}>{event.status.toLowerCase()}</Badge>
      <Badge tone="neutral">{event.source_authority >= 3 ? "official source" : "news report"}</Badge>
      {event.cluster.size > 1 && <Badge tone="neutral">one of {event.cluster.size} reports of the same event</Badge>}
      {event.cluster.contested && <Badge tone="warn">sources disagree</Badge>}
      {event.time_state === "AMBIGUOUS" && <Badge tone="warn">time unclear: not point-in-time eligible</Badge>}
    </p>
    <dl className="mt-2 grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-2 text-sm">
      <div><dt className="font-medium text-muted">Companies</dt><dd className="break-words">{event.issuer_ids.length ? event.issuer_ids.join(", ") : "None could be confirmed"}</dd></div>
      <div><dt className="font-medium text-muted">Happened</dt><dd>{event.occurred_date ?? "Not stated"}</dd></div>
      <div><dt className="font-medium text-muted">Published by the source</dt><dd>{when(event.published_at, "Not stated by the source")}</dd></div>
      <div><dt className="font-medium text-muted">Available to this system</dt><dd>{when(event.available_at, "")}</dd></div>
    </dl>
    {event.entities.length > 0 && <><h5 className="mt-3 text-sm font-medium text-muted">Company matching</h5><ul className="mt-1 list-disc space-y-1 pl-5 text-sm">
      {event.entities.map((link, index) => <li key={`${index}:${link.mention}`} className="break-words"><span className="font-mono">{link.mention}</span>: {LINK_LABEL[link.status]}{link.issuer_id ? ` (${link.issuer_id}${link.listing_ids.length ? `, ${link.listing_ids.length} listing${link.listing_ids.length > 1 ? "s" : ""}` : ""})` : ""}{link.candidates.length ? `; candidates ${link.candidates.join(", ")}` : ""}</li>)}</ul></>}
    {event.claims.length > 0 && <><h5 className="mt-3 text-sm font-medium text-muted">Claims</h5><ul className="mt-1 space-y-2 text-sm">
      {event.claims.map(c => <li key={c.claim_id} className="rounded-md bg-surface-2 p-3"><p className="break-words"><strong>{c.relation.replaceAll("_", " ").toLowerCase()}</strong>{c.object ? `: ${c.object}${c.unit ? ` ${c.unit}` : ""}` : ""}{c.time_window ? ` (${c.time_window})` : ""}</p>
        <p className="mt-1"><Badge tone={c.verification_state === "CONFIRMED_FILING_FACT" ? "ok" : "warn"}>{VERIFICATION_LABEL[c.verification_state]}</Badge>{c.status !== "ACTIVE" ? <span className="ml-2 text-muted">{c.status.toLowerCase()}</span> : null}</p>
        {c.contradicted_by.length > 0 && <p className="mt-1 text-warn">Contradicted by {c.contradicted_by.length} other claim{c.contradicted_by.length > 1 ? "s" : ""}; both are kept.</p>}
        <p className="mt-1 break-words text-text-dim"><span className="sr-only">Passage (plain text): </span>{c.evidence.passage}</p></li>)}</ul></>}
  </li>;
}

export default function KnowledgePanel() {
  const [asKnown, setAsKnown] = useState("");
  const [concept, setConcept] = useState("");
  const [facts, setFacts] = useState<{ items: FactRevision[]; total: number; withheld: number; asKnown: string | null; failure: Failure | null; loading: boolean }>({ items: [], total: 0, withheld: 0, asKnown: null, failure: null, loading: true });
  const [events, setEvents] = useState<{ items: EventRow[]; total: number; clusters: number; withheld: number; failure: Failure | null; loading: boolean }>({ items: [], total: 0, clusters: 0, withheld: 0, failure: null, loading: true });
  const [histories, setHistories] = useState<Record<string, HistoryState>>({});
  const [announcement, setAnnouncement] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const request = useRef(0), timer = useRef<number | undefined>(undefined), heading = useRef<HTMLHeadingElement>(null);
  const say = useCallback((message: string) => { window.clearTimeout(timer.current); setAnnouncement(""); timer.current = window.setTimeout(() => setAnnouncement(message), 40); }, []);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  /** The date input is read as UTC; the server only ever sees an explicit UTC instant. */
  const knownParam = useCallback((): string | null | undefined => {
    if (!asKnown) return null;
    const instant = Date.parse(`${asKnown}:00Z`);
    return Number.isFinite(instant) ? new Date(instant).toISOString() : undefined;
  }, [asKnown]);

  const load = useCallback(async () => {
    const instant = knownParam();
    if (instant === undefined) { setInputError("Enter a valid UTC date and time."); return; }
    setInputError(null);
    const id = ++request.current;
    setHistories({});
    setFacts(prev => ({ ...prev, items: [], failure: null, loading: true }));
    setEvents(prev => ({ ...prev, items: [], clusters: 0, failure: null, loading: true }));
    const factQuery = new URLSearchParams({ limit: "50" });
    if (concept) factQuery.set("concept", concept);
    if (instant) factQuery.set("as_known_at", instant);
    const eventQuery = new URLSearchParams({ limit: "50" });
    if (instant) eventQuery.set("as_of", instant);
    const [factResult, eventResult] = await Promise.allSettled([
      get(`/finance/facts?${factQuery}`).then(parseFacts).then(body => { if (instant && Date.parse(body.as_known_at) !== Date.parse(instant)) throw new Error("Facts returned for a different time"); return body; }),
      get(`/context/events?${eventQuery}`).then(parseEvents).then(body => { if (instant && Date.parse(body.as_of) !== Date.parse(instant)) throw new Error("Events returned for a different time"); return body; }),
    ]);
    if (id !== request.current) return;
    setFacts(factResult.status === "fulfilled" ? { items: factResult.value.facts, total: factResult.value.total, withheld: factResult.value.withheld, asKnown: factResult.value.as_known_at, failure: null, loading: false }
      : { items: [], total: 0, withheld: 0, asKnown: null, failure: failureOf(factResult.reason), loading: false });
    setEvents(eventResult.status === "fulfilled" ? { items: eventResult.value.events, total: eventResult.value.total, clusters: eventResult.value.cluster_total, withheld: eventResult.value.withheld, failure: null, loading: false }
      : { items: [], total: 0, clusters: 0, withheld: 0, failure: failureOf(eventResult.reason), loading: false });
    if (factResult.status === "fulfilled" && eventResult.status === "fulfilled") say(`Showing ${factResult.value.total} facts and ${eventResult.value.total} events.`);
  }, [knownParam, concept, say]);

  useEffect(() => { void load(); }, [load]);

  const retry = (button: HTMLButtonElement) => {
    void load().then(() => requestAnimationFrame(() => { if (!document.contains(button)) heading.current?.focus(); }));
  };

  const loadHistory = useCallback(async (factId: string, retry = false) => {
    if (histories[factId] && (!retry || histories[factId] === "loading")) return;
    const instant = facts.asKnown ?? knownParam();
    const gen = request.current;
    setHistories(prev => ({ ...prev, [factId]: "loading" }));
    try {
      const body = parseHistory(await get(`/finance/facts/${encodeURIComponent(factId)}/revisions${instant ? `?as_known_at=${encodeURIComponent(instant)}` : ""}`));
      if (body.fact_id !== factId || (instant && Date.parse(body.as_known_at) !== Date.parse(instant))) throw new Error("History does not match the request");
      if (gen === request.current) setHistories(prev => ({ ...prev, [factId]: { revisions: body.revisions, withheld: body.withheld } }));
    } catch { if (gen === request.current) setHistories(prev => ({ ...prev, [factId]: "failed" })); }
  }, [histories, knownParam, facts.asKnown]);

  const concepts = Array.from(new Set(facts.items.map(f => f.concept))).sort();
  const knownLabel = facts.asKnown ?? "";
  return <section aria-labelledby="knowledge" className="flex flex-col gap-3">
    <h2 id="knowledge" ref={heading} tabIndex={-1} className="text-lg font-semibold text-text">Financial facts and events (fixture)</h2>
    <p className="max-w-3xl text-sm text-muted">Figures and claims derived from the synthetic documents above. Each carries the exact passage it came from, and a later restatement never replaces what was known earlier. Choosing a date shows what was known then; today&apos;s rights still decide what may be shown.</p>
    <p role="status" className="sr-only">{announcement}</p>
    <div className="flex flex-wrap gap-3">
      <label className="flex min-w-0 flex-col gap-1 text-sm text-muted">Known as of (UTC)
        <input type="datetime-local" value={asKnown} onChange={event => setAsKnown(event.target.value)} className="min-h-11 rounded-md border border-border bg-surface-2 px-3 text-text" /></label>
      <label className="flex min-w-0 flex-col gap-1 text-sm text-muted">Concept
        <select value={concept} onChange={event => setConcept(event.target.value)} className="min-h-11 rounded-md border border-border bg-surface-2 px-3 text-text"><option value="">All concepts</option>{(concept && !concepts.includes(concept) ? [concept, ...concepts] : concepts).map(c => <option key={c} value={c}>{c.replaceAll("_", " ")}</option>)}</select></label>
      {asKnown && <button type="button" onClick={() => { setAsKnown(""); requestAnimationFrame(() => heading.current?.focus()); }} className="inline-flex min-h-11 items-center self-end rounded-md border border-border px-4 text-sm text-text hover:border-accent/60">Show latest</button>}
    </div>
    {inputError && <p role="alert" className="text-sm text-warn">{inputError}</p>}

    <h3 className="text-base font-semibold text-text">Financial facts</h3>
    {facts.failure && <div role="alert" className="rounded-xl border border-warn/60 bg-surface p-4"><p className="text-sm text-text">{describe(facts.failure)}</p>
      <button type="button" onClick={event => retry(event.currentTarget)} className="mt-3 inline-flex min-h-11 items-center rounded-md border border-border px-4 text-sm text-text hover:border-accent/60">Retry</button></div>}
    {facts.loading && <p className="text-sm text-muted">Loading facts…</p>}
    {!facts.loading && !facts.failure && facts.items.length === 0 && <p className="rounded-xl border border-dashed border-border p-4 text-sm text-muted">{facts.withheld > 0 ? `${facts.withheld} facts are withheld because their evidence is not currently accessible under the active rights.` : "No facts were known at that time."}</p>}
    {facts.items.length > 0 && <><p className="text-sm text-text-dim">{facts.items.length} of {facts.total} facts known as of {when(knownLabel, "now")}{facts.withheld > 0 ? `; ${facts.withheld} withheld for rights` : ""}.</p>
      <ul className="grid grid-cols-1 gap-3 lg:grid-cols-2">{facts.items.map(f => <FactRow key={f.revision_id} fact={f} history={histories[f.fact_id]} onHistory={(id, retry) => void loadHistory(id, retry)} asKnown={knownLabel} />)}</ul></>}

    <h3 className="text-base font-semibold text-text">Events and claims</h3>
    {events.failure && <div role="alert" className="rounded-xl border border-warn/60 bg-surface p-4"><p className="text-sm text-text">{describe(events.failure)}</p>
      <button type="button" onClick={event => retry(event.currentTarget)} className="mt-3 inline-flex min-h-11 items-center rounded-md border border-border px-4 text-sm text-text hover:border-accent/60">Retry</button></div>}
    {events.loading && <p className="text-sm text-muted">Loading events…</p>}
    {!events.loading && !events.failure && events.items.length === 0 && <p className="rounded-xl border border-dashed border-border p-4 text-sm text-muted">{events.withheld > 0 ? `${events.withheld} events are withheld under the active rights.` : "No events were available at that time."}</p>}
    {events.items.length > 0 && <><p className="text-sm text-text-dim">{events.items.length} of {events.total} reports, {events.clusters} distinct events{events.withheld > 0 ? `; ${events.withheld} withheld for rights` : ""}.</p>
      <ul className="grid grid-cols-1 gap-3 lg:grid-cols-2">{events.items.map(e => <EventItem key={e.event_id} event={e} />)}</ul></>}
  </section>;
}
