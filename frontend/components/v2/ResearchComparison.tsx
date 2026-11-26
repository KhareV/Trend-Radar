"use client";

import { useEffect, useMemo, useState } from "react";
import type { CompleteGeneration, ResolverMode } from "@/lib/v2/contracts";
import type { createResolver } from "@/lib/v2/resolver";
import { parseResearch, type ResearchEnvelope, type ResearchMetric } from "@/lib/v2/research";
import { groupDigits } from "@/lib/v2/knowledge";

type Scope = "CONSOLIDATED" | "STANDALONE";
type Company = { issuer: string; listings: string[]; research: ResearchEnvelope | null; reason: string | null };
type Loaded = { key: string; companies: Company[]; missing: string[]; message: string };
type Props = {
  generation: CompleteGeneration; mode: ResolverMode; ids: string[];
  resolver: ReturnType<typeof createResolver>; onBlocked: (reason: string) => void;
  onStatus: (status: string) => void;
};
const words = (value: string) => value.replaceAll("_", " ").toLowerCase();
const metricKey = (metric: ResearchMetric) => [metric.metric_id, metric.period_start, metric.period_end, metric.period_type, metric.consolidation, metric.unit, metric.method_version].join("|");

/** Company facts belong to issuers; listing-level technical evidence remains in ComparisonView. */
export default function ResearchComparison({ generation, mode, ids, resolver, onBlocked, onStatus }: Props) {
  const [scope, setScope] = useState<Scope>("CONSOLIDATED");
  const [retry, setRetry] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const pin = generation.envelope;
  const key = JSON.stringify([pin.scan_run_id, pin.manifest_sha256, pin.published_at, ids, scope, mode, retry]);
  const current = loaded?.key === key ? loaded : null;
  const status = mode !== "LIVE" ? "Offline — research unavailable; no company research is cached" : current?.message ?? "Checking company research…";
  useEffect(() => { onStatus(status); }, [onStatus, status]);
  useEffect(() => {
    if (mode !== "LIVE") return;
    let active = true;
    const controller = new AbortController();
    void (async () => {
      const identities = await Promise.all(ids.map(async listing => ({ listing, result: await resolver.resolveEvidence(generation, listing) })));
      if (!active) return;
      if (identities.some(row => row.result.mode === "RIGHTS_BLOCKED")) { onBlocked("Research identity evidence rights were revoked."); return; }
      const companies = new Map<string, Company>();
      const missing: string[] = [];
      for (const { listing, result } of identities) {
        const issuer = result.evidence?.data.identity.issuer_id;
        if (result.mode !== "LIVE" || !issuer) { missing.push(listing); continue; }
        const existing = companies.get(issuer);
        if (existing) existing.listings.push(listing);
        else companies.set(issuer, { issuer, listings: [listing], research: null, reason: null });
      }
      let denied = false;
      const results = await Promise.all([...companies.values()].map(async company => {
        try {
          const listing = company.listings[0];
          const query = new URLSearchParams({ listing_id: listing, scan_run_id: pin.scan_run_id, manifest_sha256: pin.manifest_sha256, consolidation: scope, as_known_at: pin.published_at });
          const response = await fetch(`/api/v2/issuers/${encodeURIComponent(company.issuer)}/research?${query}`, { cache: "no-store", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]) });
          if (response.status === 403) { denied = true; throw new Error("Research disabled or data rights blocked on this server."); }
          if (!response.ok) throw new Error("Company research unavailable from the server.");
          const research = parseResearch(await response.json(), { issuer_id: company.issuer, listing_id: listing, scan_run_id: pin.scan_run_id, manifest_sha256: pin.manifest_sha256, consolidation: scope, as_known_at: pin.published_at });
          return { ...company, research };
        } catch (error) {
          return { ...company, reason: error instanceof Error && error.name !== "TypeError" && error.name !== "TimeoutError" ? error.message : "Offline or unavailable. No cached company research is shown." };
        }
      }));
      if (!active) return;
      const available = results.filter(company => company.research).length;
      // Any denial suppresses the whole research set, including sibling requests that succeeded.
      setLoaded({ key, companies: denied ? [] : results, missing, message: denied ? "Research disabled or rights blocked — all company research withheld" : available === results.length && !missing.length && available > 0 ? "Live · synthetic company research" : available ? "Partial company research — some companies unavailable" : "Company research unavailable" });
    })().catch(() => { if (active) setLoaded({ key, companies: [], missing: ids, message: "Company research unavailable — identity validation failed" }); });
    return () => { active = false; controller.abort(); };
  }, [generation, ids, key, mode, onBlocked, pin, resolver, scope]);
  const companies = useMemo(() => current?.companies ?? [], [current]);
  const metrics = useMemo(() => [...new Map(companies.flatMap(company => company.research?.derived_metrics ?? []).map(metric => [metricKey(metric), metric])).values()], [companies]);
  const name = (listing: string) => pin.data.items.find(row => row.listing_id === listing)?.ticker ?? listing;
  return <section aria-labelledby="research-comparison" className="space-y-3 rounded border border-border p-4">
    <h2 id="research-comparison" className="text-lg font-semibold">Company research comparison (synthetic fixture)</h2>
    <p className="text-sm text-muted">Financial disclosures are shown once per issuer, even when two exchange listings are selected. Technical observations above remain listing specific. Values describe evidence; they are not investment recommendations.</p>
    <label className="block text-sm">Financial scope<select value={scope} onChange={event => setScope(event.target.value as Scope)} className="ml-2 min-h-11 rounded border border-control bg-surface px-2"><option value="CONSOLIDATED">Consolidated</option><option value="STANDALONE">Standalone</option></select></label>
    <p role="status" className="break-words text-sm">{status}</p>
    {mode === "LIVE" ? <button type="button" disabled={!current} onClick={() => setRetry(value => value + 1)} className="min-h-11 rounded border border-control px-3 text-sm disabled:opacity-60">Refresh company research</button> : null}
    {current?.missing.length ? <p className="break-words text-sm text-warn">Issuer identity unavailable from live evidence: {current.missing.map(name).join(", ")}. No financial figures are inferred.</p> : null}
    {companies.length ? <>
      <div role="region" aria-label="Company financial comparison table" tabIndex={0} className="overflow-x-auto rounded border border-border">
        <table className="w-full text-left text-sm"><caption className="p-3 text-left">Exact derived values by financial period and scope. A row is comparable only when every issuer has an available metric with matching period, scope, unit and method.</caption>
          <thead><tr><th scope="col" className="min-w-48 p-3">Metric and comparability</th>{companies.map(company => <th key={company.issuer} scope="col" className="min-w-48 break-words p-3">{company.listings.map(name).join(" / ")}<span className="block font-normal">Issuer {company.issuer}{company.listings.length > 1 ? " · shared financial disclosures" : ""}</span></th>)}</tr></thead>
          <tbody>{metrics.map(metric => {
            const values = companies.map(company => company.research?.derived_metrics.find(value => metricKey(value) === metricKey(metric)));
            const comparable = companies.length > 1 && !current?.missing.length && values.every(value => value?.state === "AVAILABLE");
            return <tr key={metricKey(metric)} className="border-t border-border"><th scope="row" className="break-words p-3 align-top font-normal"><strong>{words(metric.metric_id)}</strong><span className="block">{metric.period_start} to {metric.period_end} · {words(metric.period_type)} · {words(metric.consolidation)}</span><span className="block">{comparable ? "Comparable" : "Not comparable — missing, unavailable or different period/scope; at least two issuers required"}</span><span className="block text-muted">{metric.definition} · {metric.method_version}</span></th>{values.map((value, index) => <td key={companies[index].issuer} className="break-words p-3 align-top">{value ? <>{value.state === "AVAILABLE" && value.value !== null ? `${groupDigits(value.value)} ${value.unit}` : `${words(value.state)}: ${value.reason}`}<span className="block text-xs text-muted">Input revisions: {value.input_revision_ids.join(", ") || "none"}</span></> : companies[index].reason ?? "Unavailable for this exact period and scope"}</td>)}</tr>;
          })}</tbody>
        </table>
      </div>
      {!metrics.length ? <p className="text-sm">No derived financial metrics available for the selected scope.</p> : null}
      <div role="region" aria-label="Company event comparison table" tabIndex={0} className="overflow-x-auto rounded border border-border">
        <table className="w-full text-left text-sm"><caption className="p-3 text-left">Source-backed events by issuer and first availability. Events in different columns are separate observations; their dates do not establish a shared cause or effect.</caption>
          <thead><tr>{companies.map(company => <th key={company.issuer} scope="col" className="min-w-64 break-words p-3">{company.listings.map(name).join(" / ")} · issuer {company.issuer}</th>)}</tr></thead>
          <tbody><tr>{companies.map(company => <td key={company.issuer} className="break-words border-t border-border p-3 align-top">{company.research ?
            company.research.events.length ? <ol className="list-decimal space-y-2 pl-5">{[...company.research.events].sort((a, b) => a.available_at.localeCompare(b.available_at)).map(event =>
              <li key={event.event_id}>{words(event.event_type)} · {words(event.status)} · occurred {event.occurred_date ?? "not stated"} · published {event.published_at ?? "not stated"} · first available {event.available_at}.
                <span className="block text-muted">Source {event.source_id}, document {event.document_id}, revision {event.revision_no}{event.supersedes_event_id ? `, supersedes ${event.supersedes_event_id}` : ""}; {event.claims.length} rights-permitted claim(s){event.claims.some(claim => claim.contradicted_by.length > 0) ? ", contradictory claims present" : ""}.</span></li>)}</ol> : "No rights-permitted event available for this issuer and cutoff." : company.reason ?? "Unavailable"}</td>)}</tr></tbody>
        </table>
      </div>
      {companies.map(company => <div key={company.issuer} className="break-words text-sm"><h3 className="font-semibold">{company.listings.map(name).join(" / ")} · issuer {company.issuer}</h3>{company.research ? <><p>As known at {company.research.as_known_at} · scope {words(company.research.consolidation)}</p><ul className="list-disc pl-5">{Object.entries(company.research.coverage).map(([area, coverage]) => <li key={area}>{area}: {words(coverage.state)} · {coverage.visible} visible · {coverage.withheld} withheld{coverage.truncated ? " · truncated" : ""}{coverage.reason ? ` · ${coverage.reason}` : ""}</li>)}</ul>{company.research.limitations.map((limitation, index) => <p key={index} className="text-muted">{limitation}</p>)}</> : <p>{company.reason}</p>}</div>)}
    </> : null}
  </section>;
}
