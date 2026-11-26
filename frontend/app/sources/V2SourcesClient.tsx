"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useReportProvenance } from "@/components/ProvenanceRibbon";
import KnowledgePanel from "@/components/v2/KnowledgePanel";
import { MODE_LABEL, SOURCE_TYPES, STATE_LABEL, flagLabel, parseDocuments, parseSources, type DocumentView, type SourceView, type SourcesEnvelope } from "@/lib/v2/context";

const BASE = typeof window === "undefined" ? `${process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000"}/api/v2/context` : "/api/v2/context";
const PAGE = 10;

type Failure = { kind: "DISABLED" | "UNAVAILABLE" | "REJECTED" | "OFFLINE" | "INVALID"; code?: string };
class ContextFailure extends Error { constructor(readonly failure: Failure) { super(failure.kind); } }

async function get(path: string): Promise<unknown> {
  let response: Response;
  try { response = await fetch(`${BASE}${path}`, { cache: "no-store", signal: AbortSignal.timeout(4000) }); } catch { throw new ContextFailure({ kind: "OFFLINE" }); }
  if (!response.ok) {
    const body: { detail?: { code?: unknown } } | null = await response.json().catch(() => null);
    const code = typeof body?.detail?.code === "string" ? body.detail.code : undefined;
    throw new ContextFailure({ kind: response.status === 403 ? "DISABLED" : response.status === 404 || response.status === 422 ? "REJECTED" : "UNAVAILABLE", code });
  }
  return response.json();
}
const failureOf = (error: unknown): Failure => error instanceof ContextFailure ? error.failure : { kind: "INVALID" };
const MESSAGE: Record<Failure["kind"], string> = {
  DISABLED: "Context sources are disabled on this server (default-deny). Nothing is shown.",
  UNAVAILABLE: "The context store is unavailable. Nothing is shown.",
  REJECTED: "The server rejected the request. Nothing is shown.",
  OFFLINE: "The server cannot be reached, and nothing is read from a browser cache. Source status cannot be verified.",
  INVALID: "The response failed validation and was discarded. Nothing is shown.",
};
const describe = (failure: Failure) => failure.code === "CONTEXT_STORE_NOT_ACTIVE" ? "The context store has not been initialised or was rolled back, so there are no documents to show. (CONTEXT_STORE_NOT_ACTIVE)"
  : `${MESSAGE[failure.kind]}${failure.code ? ` (${failure.code})` : ""}`;
const when = (value: string | null, none: string) => (value ? `${value.replace("T", " ").replace(/\.\d+/, "").replace(/\+00:00$|Z$/, "")} UTC` : none);

function Badge({ children, tone }: { children: React.ReactNode; tone: "ok" | "warn" | "neutral" }) {
  const cls = tone === "ok" ? "border-bull/60 text-bull" : tone === "warn" ? "border-warn/70 text-warn" : "border-border text-text-dim";
  return <span className={`inline-flex min-h-6 items-center rounded-md border px-2 text-xs font-medium ${cls}`}>{children}</span>;
}

function Fact({ term, children }: { term: string; children: React.ReactNode }) {
  return <div className="min-w-0"><dt className="text-sm font-medium text-muted">{term}</dt><dd className="mt-0.5 break-words text-sm text-text">{children}</dd></div>;
}

function SourceCard({ source }: { source: SourceView }) {
  const attempt = source.last_attempt;
  const stored = Object.entries(source.coverage.documents).filter(([state]) => state !== "REVOKED");
  const withdrawn = source.coverage.documents.REVOKED ?? 0;
  return <li className="rounded-xl border border-border bg-surface p-4 shadow-card">
    <h3 className="break-words text-base font-semibold text-text">{source.display_name}</h3>
    <p className="mt-1 flex flex-wrap items-center gap-2 text-sm">
      <Badge tone={source.mode === "SYNTHETIC_ONLY" ? "ok" : "warn"}>{MODE_LABEL[source.mode]}</Badge>
      <Badge tone="neutral">{source.synthetic ? "Synthetic fixture" : "Real candidate (not connected)"}</Badge>
    </p>
    <p className="mt-2 break-words text-sm text-muted">{source.mode_reason}</p>
    <dl className="mt-3 grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-2">
      <Fact term="Operator">{source.operator}</Fact>
      <Fact term="Document types">{source.source_types.map(t => t.replaceAll("_", " ").toLowerCase()).join(", ")}</Fact>
      <Fact term="Access route">{source.access_route}</Fact>
      <Fact term="Credential">{source.credential_state === "NOT_REQUIRED" ? "Not required" : source.credential_state === "CONFIGURED" ? "Configured (value never shown)" : "Required and missing"}</Fact>
      <Fact term="Authentication">{source.auth_mode}</Fact>
      <Fact term="Rate limit">{source.rate_limit}{source.rate_limit_status === "UNKNOWN" ? "" : ` (${source.rate_limit_status.toLowerCase().replaceAll("_", " ")})`}</Fact>
      <Fact term="Historical coverage">{source.historical_depth}</Fact>
      <Fact term="Cost">{source.cost_category.toLowerCase().replaceAll("_", " ")}</Fact>
      <Fact term="Retention (default)">{source.default_retention_days == null ? "Unknown until an agreement is recorded" : `${source.default_retention_days} days`}</Fact>
      {source.coverage_withheld && <Fact term="Coverage">Withheld: display rights for this source are not currently granted, so its counts and dates are not shown.</Fact>}
      <Fact term="Last attempt">{attempt ? `${attempt.status.toLowerCase()}${attempt.error_class ? ` (${attempt.error_class})` : ""} · ${when(attempt.started_at, "")}` : "Never run"}</Fact>
      <Fact term="Last completed pass">{when(source.coverage.last_complete_at, "Never completed")}</Fact>
      <Fact term="Last seen document">{when(source.coverage.last_seen_at, "None")}</Fact>
      <Fact term="Documents stored">{stored.length === 0 ? "None" : stored.map(([state, n]) => `${n} ${(STATE_LABEL[state] ?? state).toLowerCase()}`).join(" · ")}{withdrawn > 0 ? ` · ${withdrawn} withdrawn (rights revoked, content removed)` : ""}</Fact>
      <Fact term="Quarantined items">{source.coverage.quarantined === 0 ? "None" : `${source.coverage.quarantined} (${Object.entries(source.coverage.quarantine_reasons).map(([reason, n]) => `${reason} ×${n}`).join(", ")})`}</Fact>
      {source.coverage.unresolved_issuer > 0 && <Fact term="Without a confirmed company">{source.coverage.unresolved_issuer} documents</Fact>}
    </dl>
    {source.reference_url && <p className="mt-3 break-all text-sm text-muted">Reference page (not contacted by this application): <span className="font-mono">{source.reference_url}</span></p>}
    <details className="mt-3">
      <summary className="min-h-11 cursor-pointer py-2 text-sm text-accent">Rights by operation ({source.rights.length})</summary>
      <div role="region" aria-label={`Rights decisions for ${source.display_name}`} tabIndex={0} className="max-h-96 overflow-auto">
        <table className="w-full min-w-[420px] text-left text-sm">
          <caption className="p-2 text-left text-muted">Each operation is decided separately. No record means denied.</caption>
          <thead><tr><th scope="col" className="p-2">Operation</th><th scope="col" className="p-2">Applies to</th><th scope="col" className="p-2">Decision</th><th scope="col" className="p-2">Reason</th></tr></thead>
          <tbody>{source.rights.map((row, index) => <tr key={`${index}:${row.operation}:${row.asset_field}`} className="border-t border-border">
            <th scope="row" className="p-2 font-normal">{row.operation.replaceAll("_", " ")}</th><td className="p-2">{row.asset_field.replace("document_", "")}</td>
            <td className="p-2 font-medium">{row.allowed ? "Allowed" : "Denied"}</td><td className="p-2 break-words">{row.reason.replaceAll("_", " ").toLowerCase()}</td></tr>)}</tbody>
        </table>
      </div>
    </details>
    {!source.synthetic && <details className="mt-1"><summary className="min-h-11 cursor-pointer py-2 text-sm text-accent">What the owner must establish before any use</summary><p className="break-words pb-2 text-sm text-muted">{source.owner_gate}</p><p className="break-words pb-2 text-sm text-muted">{source.notes}</p></details>}
  </li>;
}

function DocumentItem({ doc, headingRef }: { doc: DocumentView; headingRef?: (node: HTMLHeadingElement | null) => void }) {
  return <li className="rounded-xl border border-border bg-surface p-4 shadow-card">
    <h3 ref={headingRef} tabIndex={-1} className="break-words text-base font-semibold text-text">{doc.title || "Untitled document"}</h3>
    <p className="mt-1 flex flex-wrap items-center gap-2 text-sm">
      <Badge tone={doc.state === "RETAINED" ? "ok" : "warn"}>{STATE_LABEL[doc.state]}</Badge>
      <Badge tone="neutral">{doc.source_type.replaceAll("_", " ").toLowerCase()}</Badge>
      <Badge tone="neutral">revision {doc.revision_no}</Badge>
    </p>
    {doc.excerpt && <p className="mt-2 break-words rounded-md bg-surface-2 p-3 text-sm text-text-dim"><span className="sr-only">Excerpt (plain text): </span>{doc.excerpt}</p>}
    <dl className="mt-3 grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-2">
      <Fact term="Published by the source">{when(doc.published_at, "Not stated by the source")}</Fact>
      <Fact term="Event date">{doc.event_date ?? "Not stated"}</Fact>
      <Fact term="First seen by this system">{when(doc.first_seen_at, "")}</Fact>
      <Fact term="Available to this system from">{when(doc.available_at, "")}</Fact>
      <Fact term="Source">{doc.source_id}</Fact>
      {doc.retention_until && <Fact term="Text retained until">{when(doc.retention_until, "")}</Fact>}
    </dl>
    <h4 className="mt-3 text-sm font-medium text-muted">Companies named</h4>
    {doc.issuer_links.length === 0 ? <p className="text-sm text-muted">No company identifiers were supplied.</p> :
      <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">{doc.issuer_links.map((link, index) => <li key={`${index}:${link.ref_kind}:${link.ref_value}`} className="break-words">
        {link.ref_kind.replaceAll("_", " ").toLowerCase()} <span className="font-mono">{link.ref_value}</span>: {link.resolution === "RESOLVED" ? `confirmed as ${link.issuer_id}` : link.resolution === "PROVISIONAL" ? `provisional match ${link.issuer_id}` : link.resolution === "AMBIGUOUS" ? "ambiguous, not chosen" : "not matched to any company"}{link.note ? ` (${link.note.replaceAll("_", " ").toLowerCase()})` : ""}</li>)}</ul>}
    {doc.flags.length > 0 && <><h4 className="mt-3 text-sm font-medium text-muted">Notes on this document</h4><ul className="mt-1 list-disc space-y-1 pl-5 text-sm">{doc.flags.map((flag, index) => <li key={`${index}:${flag}`} className="break-words">{flagLabel(flag)}</li>)}</ul></>}
    {doc.source_url && <p className="mt-3 break-all text-sm text-muted">Source link (shown as text; this page does not open it): <span className="font-mono">{doc.source_url}</span></p>}
    <p className="mt-2 text-sm text-muted">Content fingerprint <span className="break-all font-mono">{doc.content_hash?.slice(0, 16) ?? "unavailable"}</span> · governed by rights record <span className="break-all font-mono">{doc.rights_id}</span> (synthetic fixture only).</p>
  </li>;
}

interface DocState { items: DocumentView[]; total: number; tombstones: number; withheldOnPages: number; next: string | null; failure: Failure | null; loading: boolean; settled: boolean }
const EMPTY_DOCS: DocState = { items: [], total: 0, tombstones: 0, withheldOnPages: 0, next: null, failure: null, loading: true, settled: false };

export default function V2SourcesClient() {
  const report = useReportProvenance();
  const [sources, setSources] = useState<{ value: SourcesEnvelope | null; failure: Failure | null; loading: boolean }>({ value: null, failure: null, loading: true });
  const [docs, setDocs] = useState<DocState>(EMPTY_DOCS);
  const [options, setOptions] = useState<SourceView[]>([]);            // last known fixture sources, so a selected filter keeps its option after a failed refresh
  const [source, setSource] = useState(""), [type, setType] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const [knowledgeVersion, setKnowledgeVersion] = useState(0);
  const sourcesRequest = useRef(0), docsRequest = useRef(0), timer = useRef<number | undefined>(undefined);
  const docsAlert = useRef<HTMLDivElement>(null), moreButton = useRef<HTMLButtonElement>(null), heading = useRef<HTMLHeadingElement>(null), firstNew = useRef<HTMLHeadingElement | null>(null), focusAfter = useRef<"page" | "more" | null>(null), previousCount = useRef(0);

  // One persistent polite region. Clearing it first makes a repeated identical message announce again.
  const say = useCallback((message: string) => { window.clearTimeout(timer.current); setAnnouncement(""); timer.current = window.setTimeout(() => setAnnouncement(message), 40); }, []);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const loadSources = useCallback(async () => {
    const id = ++sourcesRequest.current;
    setSources(prev => ({ ...prev, loading: true }));
    try {
      const value = parseSources(await get("/sources"));
      if (id !== sourcesRequest.current) return;
      setSources({ value, failure: null, loading: false });
      setOptions(value.sources.filter(s => s.synthetic));
    } catch (error) {
      if (id !== sourcesRequest.current) return;
      setSources({ value: null, failure: failureOf(error), loading: false });          // a failed refresh never leaves an earlier "live" view on screen
    }
  }, []);

  const query = useCallback((cursor: string | null) => {
    const params = new URLSearchParams({ limit: String(PAGE) });
    if (source) params.set("source_id", source);
    if (type) params.set("source_type", type);
    if (cursor) params.set("cursor", cursor);
    return `/documents?${params}`;
  }, [source, type]);

  const loadDocuments = useCallback(async (cursor: string | null) => {
    const id = ++docsRequest.current;
    previousCount.current = cursor ? docs.items.length : 0;
    firstNew.current = null;
    setDocs(prev => ({ ...(cursor ? prev : EMPTY_DOCS), failure: null, loading: true }));
    try {
      const page = parseDocuments(await get(query(cursor)));
      if (id !== docsRequest.current) return;
      setDocs(prev => {
        const known = new Set((cursor ? prev.items : []).map(d => d.document_id));
        return { items: [...(cursor ? prev.items : []), ...page.documents.filter(d => !known.has(d.document_id))], total: page.total, tombstones: page.withheld,
          withheldOnPages: (cursor ? prev.withheldOnPages : 0) + page.withheld_on_page, next: page.next_cursor, failure: null, loading: false, settled: true };
      });
    } catch (error) {
      if (id !== docsRequest.current) return;
      setDocs(prev => ({ ...(cursor ? prev : EMPTY_DOCS), failure: failureOf(error), loading: false, settled: true }));
    }
  }, [query, docs.items.length]);

  useEffect(() => { void loadSources(); }, [loadSources]);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- reload only when the selection changes, not when the item count does
  useEffect(() => { void loadDocuments(null); }, [source, type]);

  // One combined status for the provenance ribbon: it never claims more than both requests established.
  const bothSettled = !sources.loading && docs.settled && !docs.loading;
  const ribbonText = !bothSettled ? "Checking…" : sources.value && !docs.failure ? `Live · synthetic fixture API · store ${sources.value.store_state.toLowerCase().replace("_", " ")}`
    : sources.value && docs.failure ? `Sources live · documents not available (${docs.failure.code ?? docs.failure.kind.toLowerCase()})`
    : sources.failure && !docs.failure && docs.settled ? `Sources not available (${sources.failure.code ?? sources.failure.kind.toLowerCase()}) · documents live`
    : sources.failure ? `Not available · ${sources.failure.kind.toLowerCase()}${sources.failure.code ? ` (${sources.failure.code})` : ""}` : "Checking…";
  useEffect(() => { report(null, { label: "Context", text: ribbonText }); }, [report, ribbonText]);

  // Announce settled results once, and move focus where a keyboard user needs it after an explicit action.
  const settledKey = bothSettled ? `${sources.value ? "s" : "f"}:${docs.failure ? "f" : `${docs.items.length}/${docs.total}`}` : "";
  useEffect(() => {
    if (!bothSettled) return;
    if (docs.failure || sources.failure) { /* the alert regions announce failures */ }
    else if (docs.items.length === 0) say(docs.withheldOnPages + docs.tombstones > 0 && docs.next ? "No displayable documents on this page; more may follow." : "No documents match.");
    else say(`Showing ${docs.items.length} of ${docs.total} documents.`);
    if (focusAfter.current === "page") heading.current?.focus();
    else if (focusAfter.current === "more") (docs.failure ? docsAlert.current : docs.items.length > previousCount.current ? firstNew.current : moreButton.current ?? heading.current)?.focus();
    focusAfter.current = null;
  }, [settledKey]); // eslint-disable-line react-hooks/exhaustive-deps -- announce per settled result, not per render

  const reload = () => { focusAfter.current = "page"; setKnowledgeVersion(version => version + 1); void loadSources(); void loadDocuments(null); };
  const more = () => { if (docs.loading || !docs.next) return; focusAfter.current = "more"; void loadDocuments(docs.next); };

  const value = sources.value;
  const groups = value ? { synthetic: value.sources.filter(s => s.synthetic), real: value.sources.filter(s => !s.synthetic) } : null;
  const runnable = value ? value.sources.filter(s => s.mode === "SYNTHETIC_ONLY").length : 0;
  const withheldTotal = docs.tombstones + docs.withheldOnPages;
  return <div className="fade-up flex flex-col gap-6">
    <div>
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-semibold tracking-tightest text-text">Data sources and rights</h1>
      <p className="mt-1 max-w-3xl text-sm text-muted">What each context source is, whether it may be used, and what has actually been collected. Everything shown here is a synthetic fixture. Discovering a source is not permission to use it.</p>
    </div>
    <p role="status" className="sr-only">{announcement}</p>

    {sources.loading && !value && <p className="rounded-xl border border-dashed border-border p-4 text-sm text-muted">Loading source status…</p>}
    {sources.failure && <div role="alert" className="rounded-xl border border-warn/60 bg-surface p-4">
      <p className="text-sm text-text">{describe(sources.failure)}</p>
      <button type="button" onClick={reload} className="mt-3 inline-flex min-h-11 items-center rounded-md border border-border px-4 text-sm text-text hover:border-accent/60">Retry</button>
    </div>}

    {value && groups && <>
      <section aria-labelledby="summary" className="rounded-xl border border-border bg-surface p-4">
        <h2 id="summary" className="text-lg font-semibold text-text">Summary</h2>
        <p className="mt-1 text-sm text-text-dim">{value.statement}</p>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-text-dim">
          <li>{groups.real.length} real candidate sources: {groups.real.filter(s => s.mode === "RIGHTS_BLOCKED").length} blocked for lack of recorded rights, none connected.</li>
          <li>{groups.synthetic.length} synthetic fixture sources: {runnable} can run, {groups.synthetic.length - runnable} disabled or not configured.</li>
          <li>Store: {value.store_state === "ACTIVE" ? "active" : value.store_state === "DISABLED" ? "disabled (rolled back; data kept)" : "not initialised"}. Generated {when(value.generated_at, "")}.</li>
        </ul>
        <button type="button" onClick={reload} className="mt-3 inline-flex min-h-11 items-center rounded-md border border-border px-4 text-sm text-text hover:border-accent/60">Refresh</button>
      </section>
      <section aria-labelledby="synthetic"><h2 id="synthetic" className="text-lg font-semibold text-text">Synthetic fixture sources</h2>
        <ul className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">{groups.synthetic.map(s => <SourceCard key={s.source_id} source={s} />)}</ul></section>
      <section aria-labelledby="real"><h2 id="real" className="text-lg font-semibold text-text">Real candidate sources (not connected)</h2>
        <ul className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">{groups.real.map(s => <SourceCard key={s.source_id} source={s} />)}</ul></section>
    </>}

    <section aria-labelledby="documents">
      <h2 id="documents" className="text-lg font-semibold text-text">Collected document metadata</h2>
      <p className="mt-1 text-sm text-muted">Titles, clocks, company matches and short excerpts only. Full text is never shown here.</p>
      <div className="mt-3 flex flex-wrap gap-3">
        <label className="flex min-w-0 flex-col gap-1 text-sm text-muted">Source
          <select value={source} onChange={event => setSource(event.target.value)} className="min-h-11 rounded-md border border-border bg-surface-2 px-3 text-text">
            <option value="">All sources</option>{options.map(s => <option key={s.source_id} value={s.source_id}>{s.display_name}</option>)}
          </select></label>
        <label className="flex min-w-0 flex-col gap-1 text-sm text-muted">Document type
          <select value={type} onChange={event => setType(event.target.value)} className="min-h-11 rounded-md border border-border bg-surface-2 px-3 text-text">
            <option value="">All types</option>{SOURCE_TYPES.map(t => <option key={t} value={t}>{t.replaceAll("_", " ").toLowerCase()}</option>)}
          </select></label>
      </div>
      {docs.failure && <div role="alert" ref={docsAlert} tabIndex={-1} className="mt-3 rounded-xl border border-warn/60 bg-surface p-4"><p className="text-sm text-text">{describe(docs.failure)}</p>
        <button type="button" onClick={() => { focusAfter.current = docs.items.length ? "more" : null; void loadDocuments(docs.items.length ? docs.next : null); }} className="mt-3 inline-flex min-h-11 items-center rounded-md border border-border px-4 text-sm text-text hover:border-accent/60">Retry documents</button></div>}
      {docs.loading && docs.items.length === 0 && !docs.failure && <p className="mt-3 text-sm text-muted">Loading documents…</p>}
      {!docs.failure && !docs.loading && docs.items.length === 0 && <p className="mt-3 rounded-xl border border-dashed border-border p-4 text-sm text-muted">
        {docs.next ? `No displayable documents on this page (${docs.withheldOnPages} withheld because their display or retention rights are not currently granted). More may follow.`
          : withheldTotal > 0 ? `${withheldTotal} documents are withheld because their display rights are not currently granted or were withdrawn.` : "No documents match. Nothing has been ingested for this selection."}</p>}
      {docs.items.length > 0 && <p className="mt-3 text-sm text-text-dim">Showing {docs.items.length} of {docs.total} documents{docs.tombstones > 0 ? `; ${docs.tombstones} withdrawn and never listed` : ""}{docs.withheldOnPages > 0 ? `; ${docs.withheldOnPages} left out for rights on the pages loaded` : ""}.</p>}
      {docs.items.length > 0 && <ul className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">{docs.items.map((doc, index) =>
        <DocumentItem key={doc.document_id} doc={doc} headingRef={index === previousCount.current ? node => { firstNew.current = node; } : undefined} />)}</ul>}
      {docs.next && <button type="button" ref={moreButton} aria-disabled={docs.loading} onClick={more} className="mt-3 inline-flex min-h-11 items-center rounded-md border border-border px-4 text-sm text-text hover:border-accent/60 aria-disabled:opacity-60">{docs.loading ? "Loading…" : "Load more"}</button>}
    </section>
    {process.env.NEXT_PUBLIC_TR_V2_KNOWLEDGE === "1" && <KnowledgePanel key={knowledgeVersion} />}
  </div>;
}
