"use client";

import Link from "next/link";
import { useState, type KeyboardEvent } from "react";
import { groupDigits, type EventRow, type FactRevision } from "@/lib/v2/knowledge";
import type { PriceBar, StockEvidence } from "@/lib/v2/evidence";
import type { ResearchCoverage, ResearchEnvelope, ResearchItem, ResearchMetric } from "@/lib/v2/research";

const STATEMENTS: Record<string, { name: string; concepts: Set<string> }> = {
  income: { name: "Income statement", concepts: new Set(["revenue", "ebitda", "ebit", "depreciation_amortisation", "net_profit_attributable", "net_interest_income"]) },
  balance: { name: "Balance sheet", concepts: new Set(["total_assets", "total_liabilities", "current_liabilities", "borrowings", "total_equity", "deposits", "advances", "gross_npa_ratio"]) },
  cash: { name: "Cash flow", concepts: new Set(["operating_cash_flow", "capex", "free_cash_flow"]) },
};
const METRICS: Record<string, string> = {
  pe: "P/E", pb: "P/B", ev_ebitda: "EV/EBITDA", roe: "ROE", roce: "ROCE", operating_margin: "Operating margin",
  revenue_growth: "Revenue growth", profit_growth: "Profit growth", debt_to_equity: "Debt/equity", debt_to_assets: "Debt/assets",
};
const GOVERNANCE = new Set(["GOVERNANCE", "OWNERSHIP", "MANAGEMENT_CHANGE"]);
const tone = "rounded border border-border bg-surface p-3 text-sm";
const instant = (value: string | null) => value ? `${value.replace("T", " ").replace(/\.\d+/, "").replace(/\+00:00$|Z$/, "")} UTC` : "Not stated";
const period = (fact: FactRevision) => fact.period_type === "POINT" ? `at ${fact.period_end}` : `${fact.period_start} to ${fact.period_end} (${fact.period_type.toLowerCase().replaceAll("_", " ")})`;
const amount = (fact: FactRevision) => fact.value_reported === null ? fact.value_state.replaceAll("_", " ").toLowerCase() :
  `${groupDigits(fact.value_reported)} ${fact.currency === null ? "as reported" : `${fact.scale?.toLowerCase() ?? "units"} ${fact.currency}`}`;

export function CoverageNotice({ title, coverage }: { title: string; coverage: ResearchCoverage }) {
  return <p className={tone}>{title}: {coverage.state.replaceAll("_", " ").toLowerCase()}; {coverage.visible} visible, {coverage.withheld} withheld{coverage.truncated ? ", result bounded" : ""}{coverage.reason ? ` (${coverage.reason.replaceAll("_", " ").toLowerCase()})` : ""}.</p>;
}

function FactTable({ title, facts }: { title: string; facts: FactRevision[] }) {
  return <section className="space-y-2" aria-label={title}>
    <h3 className="text-base font-semibold">{title}</h3>
    {facts.length === 0 ? <p className="text-sm text-muted">No source-backed {title.toLowerCase()} observation is available for this selection.</p> :
      <div role="region" tabIndex={0} aria-label={`${title} table, scroll for columns`} className="overflow-x-auto rounded border border-border">
        <table className="w-full min-w-[760px] text-sm"><caption className="sr-only">{title} by exact fiscal period, source vintage and scope</caption>
          <thead><tr className="border-b border-border text-left"><th scope="col" className="p-2">Period</th><th scope="col" className="p-2">Concept</th><th scope="col" className="p-2">Reported value and unit</th><th scope="col" className="p-2">Quality and revision</th><th scope="col" className="p-2">Source and availability</th></tr></thead>
          <tbody>{facts.map(f => <tr key={f.revision_id} className="border-b border-border align-top">
            <th scope="row" className="p-2 text-left font-normal">{period(f)}</th><td className="p-2">{f.concept_label}</td>
            <td className="p-2 tabular-nums">{amount(f)}{f.value_base !== null && f.currency !== null && f.scale !== "UNITS" ? <span className="block text-muted">{groupDigits(f.value_base)} {f.currency} base units</span> : null}</td>
            <td className="p-2">{f.value_state.replaceAll("_", " ").toLowerCase()} · {f.audit_status.replaceAll("_", " ").toLowerCase()} · revision {f.revision_no}{f.supersedes_revision_id ? `, restates ${f.supersedes_revision_id}` : ""}{!f.pit_eligible ? " · time ambiguous" : ""}</td>
            <td className="break-all p-2">{f.evidence.source_id} · document {f.evidence.document_id} revision {f.evidence.document_revision}<span className="block">Known {instant(f.first_known_at)}</span><span className="block">Published {instant(f.filing_published_at)}</span></td>
          </tr>)}</tbody>
        </table>
      </div>}
  </section>;
}

function MetricTable({ metrics }: { metrics: ResearchMetric[] }) {
  return <section className="space-y-2"><h3 className="text-base font-semibold">Derived financial and valuation measures</h3>
    {metrics.length === 0 ? <p className="text-sm text-muted">No comparable period has enough source-backed facts for derived measures.</p> :
      <div role="region" tabIndex={0} aria-label="Derived financial measures table, scroll for columns" className="overflow-x-auto rounded border border-border">
        <table className="w-full min-w-[760px] text-sm"><caption className="sr-only">Derived values, exact periods, definitions, method, input revisions and unavailable reasons</caption>
          <thead><tr className="border-b border-border text-left"><th scope="col" className="p-2">Period and scope</th><th scope="col" className="p-2">Measure</th><th scope="col" className="p-2">Value or state</th><th scope="col" className="p-2">Definition and evidence</th></tr></thead>
          <tbody>{metrics.map((m, index) => <tr key={`${m.metric_id}:${m.period_end}:${m.consolidation}:${index}`} className="border-b border-border align-top">
            <th scope="row" className="p-2 text-left font-normal">{m.period_start} to {m.period_end} · {m.period_type.toLowerCase()} · {m.consolidation.toLowerCase()}</th>
            <td className="p-2">{METRICS[m.metric_id] ?? m.metric_id}</td>
            <td className="p-2 tabular-nums">{m.state === "AVAILABLE" ? `${groupDigits(m.value!)} ${m.unit}` : `${m.state.replaceAll("_", " ").toLowerCase()} — ${m.reason?.replaceAll("_", " ").toLowerCase()}`}</td>
            <td className="break-all p-2">{m.definition}<span className="block text-muted">Method {m.method_version}; input revisions {m.input_revision_ids.length ? m.input_revision_ids.join(", ") : "none eligible"}.</span></td>
          </tr>)}</tbody></table>
      </div>}
  </section>;
}

export function FinancialsPanel({ research }: { research: ResearchEnvelope }) {
  const [kind, setKind] = useState<"ANNUAL" | "QUARTER">("ANNUAL");
  const flows = research.facts.filter(f => f.period_type === kind);
  const point = research.facts.filter(f => f.period_type === "POINT");
  const order = (facts: FactRevision[]) => [...facts].sort((a, b) => b.period_end.localeCompare(a.period_end) || a.concept.localeCompare(b.concept));
  const selectedMetrics = research.derived_metrics.filter(m => m.period_type === kind || m.period_type === "POINT");
  return <div className="space-y-4">
    <h2 className="text-lg font-semibold">Financial statements</h2>
    <p className="text-sm text-muted">Issuer {research.issuer_id}; {research.consolidation.toLowerCase()} scope; known as of {instant(research.as_known_at)}. Quarterly and full-year flows are kept separate. Balance sheet observations are displayed at their reported dates for either flow selection.</p>
    <CoverageNotice title="Financial coverage" coverage={research.coverage.financials} />
    <label className="inline-flex flex-col gap-1 text-sm">Fiscal period type
      <select value={kind} onChange={e => setKind(e.target.value as "ANNUAL" | "QUARTER")} className="min-h-11 rounded border border-border bg-surface px-3"><option value="ANNUAL">Full year</option><option value="QUARTER">Quarter</option></select></label>
    {Object.entries(STATEMENTS).map(([key, statement]) => <FactTable key={statement.name} title={statement.name}
      facts={order((key === "balance" ? point : flows).filter(f => statement.concepts.has(f.concept)))} />)}
    <MetricTable metrics={selectedMetrics} />
    <p className="text-sm text-muted">The original filing passage is available in the Evidence tab when current rights permit it. Missing values are never replaced by zero.</p>
  </div>;
}

function localSession(event: EventRow): { date: string; afterHours: boolean; duringHours: boolean } {
  const formatter = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const parts = Object.fromEntries(formatter.formatToParts(new Date(event.available_at)).map(part => [part.type, part.value]));
  const date = `${parts.year}-${parts.month}-${parts.day}`;
  const minutes = Number(parts.hour) * 60 + Number(parts.minute);
  return { date, afterHours: minutes >= 15 * 60 + 30, duringHours: minutes >= 9 * 60 + 15 && minutes < 15 * 60 + 30 };
}
export function priceAround(event: EventRow, bars: PriceBar[], generationPublishedAt: string): { before: PriceBar | null; after: PriceBar | null; note: string } {
  if (!event.pit_eligible) return { before: null, after: null, note: "Availability is ambiguous; no event-time price overlay is shown." };
  if (Date.parse(event.available_at) > Date.parse(generationPublishedAt)) return { before: null, after: null, note: "This event became available after the pinned generation; no event-time price overlay is shown." };
  const session = localSession(event);
  const eligible = bars.filter(bar => session.afterHours || session.duringHours ? bar.session_date > session.date : bar.session_date >= session.date);
  const after = eligible[0] ?? null;
  const before = [...bars].reverse().find(bar => bar.session_date < (session.afterHours ? after?.session_date ?? "9999-12-31" : session.date)) ?? null;
  return { before, after, note: session.afterHours ? "After-hours availability: the first eligible price session is the next recorded session." :
    session.duringHours ? "Intraday availability: daily bars cannot isolate the announcement time, so the next recorded session is shown." :
      "Pre-open availability: first recorded price session on or after availability." };
}

function EventCard({ event, research }: { event: EventRow; research: ResearchEnvelope }) {
  const series = research.technical.data.price_series;
  const price = priceAround(event, series.bars, research.technical.published_at);
  const link = research.source_links?.[event.event_id] ?? null;
  const navigate = (keyEvent: KeyboardEvent<HTMLLIElement>) => {
    if (keyEvent.target !== keyEvent.currentTarget || !["ArrowDown", "ArrowUp", "Home", "End"].includes(keyEvent.key)) return;
    const siblings = [...(keyEvent.currentTarget.parentElement?.querySelectorAll<HTMLLIElement>(":scope > li[data-event-card]") ?? [])];
    const index = siblings.indexOf(keyEvent.currentTarget);
    const next = keyEvent.key === "Home" ? 0 : keyEvent.key === "End" ? siblings.length - 1 : keyEvent.key === "ArrowDown" ? Math.min(index + 1, siblings.length - 1) : Math.max(index - 1, 0);
    if (index >= 0 && siblings[next]) { keyEvent.preventDefault(); siblings[next].focus(); }
  };
  return <li data-event-card tabIndex={0} onKeyDown={navigate} className="rounded border border-border bg-surface p-4 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
    <h3 className="font-semibold">{event.event_type.replaceAll("_", " ").toLowerCase()} · {event.status.toLowerCase()}</h3>
    <dl className="mt-2 grid gap-2 text-sm sm:grid-cols-2">
      <div><dt className="font-medium">Occurred</dt><dd>{event.occurred_date ?? "Not stated"}</dd></div>
      <div><dt className="font-medium">Published</dt><dd>{instant(event.published_at)}</dd></div>
      <div><dt className="font-medium">First available</dt><dd>{instant(event.available_at)}{event.time_state === "AMBIGUOUS" ? " · ambiguous time, not PIT eligible" : ""}</dd></div>
      <div><dt className="font-medium">Source and revision</dt><dd className="break-all">{event.source_id} · document {event.document_id} · revision {event.revision_no}{event.supersedes_event_id ? ` · supersedes ${event.supersedes_event_id}` : ""}{link ? <> · <a href={link} rel="noopener noreferrer" target="_blank" className="text-accent underline">Open source</a></> : " · source link unavailable under current rights"}</dd></div>
    </dl>
    <p className="mt-2 text-sm">{price.note} {price.before ? `Before availability: ${price.before.session_date} close ${price.before.close ?? "unavailable"} INR/share.` : "No earlier recorded price."} {price.after ? `Next eligible session: ${price.after.session_date} close ${price.after.close ?? "unavailable"} INR/share, volume ${price.after.volume ?? "unavailable"} shares.` : "No later pinned price session."} Around the same period does not mean the event caused a price change.</p>
    <p className="mt-1 text-xs text-muted">Prices: listing {research.listing_id}, generation {research.technical.scan_run_id}, basis {series.price_basis ?? "undeclared"}; signal {research.technical.data.legacy_score.published_composite ?? "unavailable"} legacy_v1 points is the pinned generation snapshot, not an event-time signal.</p>
    {event.claims.length === 0 ? <p className="mt-2 text-sm text-muted">No rights-permitted claim passage is available.</p> :
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{event.claims.map(claim => <li key={claim.claim_id} className="break-words">
        {claim.verification_state.replaceAll("_", " ").toLowerCase()}: {claim.relation.replaceAll("_", " ").toLowerCase()}{claim.object ? ` — ${claim.object}${claim.unit ? ` ${claim.unit}` : ""}` : ""}.
        {claim.contradicted_by.length ? ` Contradicted by ${claim.contradicted_by.length} accessible claim(s).` : ""}
        {claim.status !== "ACTIVE" ? ` ${claim.status.toLowerCase()}.` : ""} Source claim {claim.claim_id}, known {instant(claim.first_known_at)}.
      </li>)}</ul>}
  </li>;
}

export function EventsPanel({ research }: { research: ResearchEnvelope }) {
  const ordered = [...research.events].sort((a, b) => a.available_at.localeCompare(b.available_at) || a.event_id.localeCompare(b.event_id));
  return <div className="space-y-4"><h2 className="text-lg font-semibold">Event and price timeline</h2>
    <p className="text-sm text-muted">Chronological by first availability to this system. Focus an event and use Up/Down or Home/End to move through the timeline. Reported occurrence and source publication are shown separately. Price and volume are from one pinned listing generation; proximity never establishes causation.</p>
    <CoverageNotice title="Event coverage" coverage={research.coverage.events} />
    {ordered.length ? <ol className="space-y-3" aria-label="Company events in availability order">{ordered.map(event => <EventCard key={event.event_id} event={event} research={research} />)}</ol> : <p className={tone}>No rights-permitted event was available at this research instant.</p>}
  </div>;
}

export function GovernancePanel({ research }: { research: ResearchEnvelope }) {
  const records = research.events.filter(event => GOVERNANCE.has(event.event_type));
  return <div className="space-y-4"><h2 className="text-lg font-semibold">Governance and ownership</h2>
    <p className="text-sm text-muted">Only source-backed event observations are shown. This is not a complete ownership register, shareholding history or governance rating.</p>
    <CoverageNotice title="Structured governance coverage" coverage={research.coverage.governance} />
    <CoverageNotice title="Structured ownership coverage" coverage={research.coverage.ownership} />
    {records.length ? <ol className="space-y-3">{records.map(event => <EventCard key={event.event_id} event={event} research={research} />)}</ol> : <p className={tone}>No currently accessible governance or ownership event was available at this instant.</p>}
  </div>;
}

function ItemList({ title, items }: { title: string; items: ResearchItem[] }) {
  return <section className="space-y-2"><h3 className="font-semibold">{title}</h3>{items.length ? <ul className="list-disc space-y-2 pl-5 text-sm">
    {items.map((item, index) => <li key={`${item.kind}:${item.available_at}:${index}`} className="break-words">{item.description} · {item.verification_state.replaceAll("_", " ").toLowerCase()} · available {instant(item.available_at)} · source {item.source_refs.join(", ")}{item.quant_method_id ? ` · method ${item.quant_method_id}` : ""}</li>)}</ul> :
    <p className="text-sm text-muted">No eligible {title.toLowerCase()} is available from the selected sources and vintages.</p>}</section>;
}

export function WhyNowPanel({ research }: { research: ResearchEnvelope }) {
  return <div className="space-y-4 rounded border border-border bg-surface p-4">
    <h2 className="text-lg font-semibold">Why now? Evidence inventory</h2>
    <p className="text-sm text-muted">Deterministic observations known by {instant(research.as_known_at)}. Confirmed filings, unverified claims, inferences and missing evidence are distinguished. This is descriptive, not a recommendation or forecast; context never changes legacy_v1.</p>
    <ItemList title="What changed" items={research.why_now} />
    <div className="grid gap-4 md:grid-cols-2"><ItemList title="Bull evidence" items={research.supporting} /><ItemList title="Bear and contradictory evidence" items={research.contradicting} /></div>
  </div>;
}

export function RiskPanel({ research }: { research: ResearchEnvelope }) {
  const risk = research.technical.data.risk;
  return <div className="space-y-4"><h2 className="text-lg font-semibold">Risk and liquidity</h2>
    <p className="break-words [overflow-wrap:anywhere] text-sm text-muted">Listing {research.listing_id}; generation {research.technical.scan_run_id}; method {risk.method_version}; benchmark {risk.benchmark.label}. Descriptive historical measurements only.</p>
    {risk.metrics.length ? <div role="region" tabIndex={0} aria-label="Risk metric table, scroll for columns" className="overflow-x-auto rounded border border-border"><table className="w-full min-w-[640px] text-sm"><caption className="sr-only">Risk measures with units, windows and status</caption>
      <thead><tr className="border-b border-border text-left"><th scope="col" className="p-2">Metric</th><th scope="col" className="p-2">Value and unit</th><th scope="col" className="p-2">Window</th><th scope="col" className="p-2">State and reason</th></tr></thead>
      <tbody>{risk.metrics.map(metric => <tr key={metric.name} className="border-b border-border"><th scope="row" className="p-2 text-left">{metric.name.replaceAll("_", " ")}</th><td className="p-2 tabular-nums">{metric.value ?? "—"} {metric.unit}</td><td className="p-2">{metric.window} ({metric.observations} observations)</td><td className="p-2">{metric.status.toLowerCase()}{metric.reason ? ` — ${metric.reason.replaceAll("_", " ").toLowerCase()}` : ""}</td></tr>)}</tbody></table></div> : <p className={tone}>No risk series is available in this generation.</p>}
    <p className="text-sm text-muted">Contextual events are listed separately; they do not alter these risk measures or the frozen composite.</p>
  </div>;
}

export function EvidencePanel({ research }: { research: ResearchEnvelope }) {
  const facts = research.facts, claims = research.events.flatMap(event => event.claims);
  return <div className="space-y-4"><h2 className="text-lg font-semibold">Source evidence and revisions</h2>
    <p className="text-sm text-muted">Current source rights and retention apply even to historical as-known research. Passages below are bounded authorized spans; long documents and full text are never reproduced here.</p>
    <p className={`${tone} break-all`}>Quantitative generation {research.technical.scan_run_id}, manifest SHA256 {research.technical.manifest_sha256}, published {instant(research.technical.published_at)}, method {research.technical.method_version}. Issuer {research.issuer_id}; instrument {research.instrument_id}; selected listing {research.listing_id}.</p>
    <ul className="space-y-2">{facts.map(fact => <li key={fact.revision_id} className={tone}><details><summary className="min-h-11 cursor-pointer break-words [overflow-wrap:anywhere]">{fact.concept_label} · {period(fact)} · revision {fact.revision_no} · source {fact.evidence.source_id}</summary><p className="break-words">{fact.evidence.passage}</p><p className="break-all text-muted">Document {fact.evidence.document_id} revision {fact.evidence.document_revision}; span digest {fact.evidence.span_digest}; known {instant(fact.first_known_at)}.</p></details></li>)}</ul>
    {claims.length ? <section><h3 className="font-semibold">Claim passages</h3><ul className="mt-2 space-y-2">{claims.map(claim => <li key={claim.claim_id} className={tone}><details><summary className="min-h-11 cursor-pointer break-words [overflow-wrap:anywhere]">{claim.relation.replaceAll("_", " ").toLowerCase()} · {claim.verification_state.replaceAll("_", " ").toLowerCase()} · claim {claim.claim_id}</summary><p className="break-words">{claim.evidence.passage}</p><p className="break-all text-muted">Document {claim.evidence.document_id} revision {claim.evidence.document_revision}; span digest {claim.evidence.span_digest}; known {instant(claim.first_known_at)}.</p></details></li>)}</ul></section> : <p className="text-sm text-muted">No accessible claim passage was available.</p>}
    <Link href="/sources" className="inline-flex min-h-11 items-center text-accent underline">Inspect source coverage and document metadata</Link>
  </div>;
}

export function UnavailableResearch({ reason }: { reason: string }) {
  return <div role="status" className={tone}><h2 className="font-semibold">Company context unavailable</h2><p>{reason} Technical listing evidence remains available when its own rights permit it. No financial or event value is estimated.</p></div>;
}

export type ResearchPanelData = { research: ResearchEnvelope; technical: StockEvidence };
