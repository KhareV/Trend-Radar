"use client";
import { useEffect, useId, useRef, useState } from "react";
import { parseRelationships, type RelationshipEdge, type RelationshipEnvelope, type RelationshipRequest } from "@/lib/v2/relationships";
const words = (text: string) => text.replaceAll("_", " ").toLowerCase();
type Loaded = { key: string; data: RelationshipEnvelope | null; reason: string };
const CODE_TEXT: Record<string, string> = {
  CONTEXT_DISABLED: "Relationships disabled or rights revoked. All relationship evidence is withheld.",
  RELATIONSHIPS_NOT_ACTIVE: "The relationship dataset is not active. No relationship evidence is shown.",
  RELATIONSHIPS_CHANGED_RETRY: "Evidence or rights changed while this was being read. Nothing is shown; refresh to try again.",
  AMBIGUOUS_SECTOR_ALIAS: "That sector name matches more than one sector. Use an exact sector ID; nothing is guessed.",
  INVALID_AS_KNOWN_AT: "The known-as-of time is not valid.", IN_FUTURE_AS_KNOWN_AT: "The known-as-of time is in the future.",
};
const WARNING_TEXT: [string, string][] = [
  ["UNSUPPORTED_EXPANSION", "Missing relationships mean unknown coverage, never no economic exposure."],
  ["WITHHELD_INPUTS", "Some inputs were withheld by current rights, source, revision or evidence checks; older revisions are not substituted."],
  ["BOUNDED_RESULT", "A query cost, hop, vertex or path cap was reached; coverage is partial."],
  ["CONFLICTING_CLAIMS", "Competing source assertions are retained and must be reviewed."],
  ["BENCHMARK_HOLIDAY_MISMATCH", "An observation and its benchmark session fall on different dates; nothing is forward-filled."],
  ["ALIAS_RESOLVED", "The sector name entered was not canonical; results use the canonical sector."],
];
const plain = (warning: string) => { const known = WARNING_TEXT.find(([code]) => warning.startsWith(code)); return known ? `${known[1]} (${warning.split(":")[0]})` : warning; };
const stepClass = (edge: RelationshipEdge) => edge.relationship_class === "SECTOR_HYPOTHESIS" ? "hypothesis" : edge.verification_state === "CONTESTED" || edge.conflicts_with.length > 0 || edge.conflict_withheld ? "contested" : "sourced";
class ServiceMessage extends Error {}
function failureText(error: unknown): string {
  if (error instanceof DOMException && error.name === "TimeoutError") return "The relationship service did not answer in time. No relationship evidence is shown.";
  if (error instanceof TypeError) return "Offline or unavailable. No cached relationship evidence is shown.";
  if (error instanceof Error && error.name === "AbortError") return "The request was cancelled. No relationship evidence is shown.";
  if (error instanceof SyntaxError) return "The relationship response was not valid JSON; evidence discarded.";
  return error instanceof Error ? `Invalid relationship response; evidence discarded (${error.message}).` : "Invalid relationship response; evidence discarded.";
}
/** Native tables and ordered paths provide the accessible graph; no context cache. */
export default function RelationshipPanel({ request, enabled = true }: { request: RelationshipRequest; enabled?: boolean }) {
  const heading = useId();
  const [retry, setRetry] = useState(0), [online, setOnline] = useState(true);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const onlineRef = useRef(true), statusRef = useRef<HTMLParagraphElement>(null);
  // `retry` only ever grows, so a key can never repeat: an answer from before going offline can never be mistaken for a fresh one.
  const key = JSON.stringify([request, retry, online, enabled]);
  const current = loaded?.key === key ? loaded : null;
  const data = online && enabled ? current?.data : null;
  useEffect(() => {
    const update = () => {
      const next = navigator.onLine;
      if (next !== onlineRef.current) { onlineRef.current = next; setLoaded(null); setRetry(value => value + 1); }
      setOnline(next);
    };
    update(); window.addEventListener("online", update); window.addEventListener("offline", update);
    return () => { window.removeEventListener("online", update); window.removeEventListener("offline", update); };
  }, []);
  useEffect(() => {
    if (!online || !enabled) return;
    let active = true;
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(new DOMException("timeout", "TimeoutError")), 5000);
    const query = new URLSearchParams({ entity_id: request.entity_id, max_hops: String(request.max_hops), max_nodes: String(request.max_nodes) });
    if (request.as_known_at) query.set("as_known_at", request.as_known_at);
    if (request.scan_run_id && request.manifest_sha256) { query.set("scan_run_id", request.scan_run_id); query.set("manifest_sha256", request.manifest_sha256); }
    void fetch(`/api/v2/relationships/explore?${query}`, { cache: "no-store", signal: controller.signal })
      .then(async response => {
        if (!response.ok) {
          const code = await response.json().then((body: unknown) => (body as { detail?: { code?: unknown } })?.detail?.code, () => undefined);
          throw new ServiceMessage(typeof code === "string" && CODE_TEXT[code] ? CODE_TEXT[code] : response.status === 403 ? CODE_TEXT.CONTEXT_DISABLED : response.status === 404 ? "No relationship dataset is connected for this selection." : response.status === 422 ? "The server rejected this relationship selection or time." : "Relationship service error. No relationship evidence is shown.");
        }
        return parseRelationships(await response.json(), request);
      })
      .then(value => { if (active) setLoaded({ key, data: value, reason: "" }); })
      .catch(error => { if (active) setLoaded({ key, data: null, reason: error instanceof ServiceMessage ? error.message : failureText(error) }); })
      .finally(() => window.clearTimeout(timer));
    return () => { active = false; window.clearTimeout(timer); controller.abort(); };
  }, [key, enabled, online, request]);
  useEffect(() => { if (current && document.activeElement === document.body) statusRef.current?.focus(); }, [current]);
  const emptyButWithheld = Boolean(data && data.edges.length === 0 && data.coverage.withheld > 0);
  const status = !enabled ? "Relationship intelligence disabled. No data requested." : !online ? "Offline. Relationships are not cached; evidence and rights cannot be verified." : !current ? "Checking relationship evidence and current rights…" : current.reason || (emptyButWithheld ? `${data!.coverage.withheld} inputs were withheld by current rights or evidence checks. Absence here is not evidence of no relationship.${request.as_known_at ? " An as-known replay also needs a historical-research right for each source; switch to the current view to see what is lawfully available now." : ""}` : data?.edges.length ? "Synthetic relationship evidence ready" : "No visible relationships for this selection. No issuer sensitivity is inferred.");
  const label = (id: string) => data?.nodes.find(n => n.entity_id === id)?.label ?? id;
  return <section aria-labelledby={heading} className="min-w-0 space-y-4 rounded border border-border bg-surface p-4">
    <h2 id={heading} className="text-xl font-semibold">Relationship evidence · synthetic fixture</h2>
    <p role="status" ref={statusRef} tabIndex={-1} className="break-words text-sm">{status}</p>
    <button type="button" aria-disabled={!enabled || !online || !current} onClick={() => { if (enabled && online && current) setRetry(value => value + 1); }} className="min-h-11 rounded border border-border px-3 text-sm aria-disabled:opacity-60">Refresh relationships and rights</button>
    {data && <>
      <p className="break-words text-sm"><strong>Results for {data.root_entity_id}</strong>, {request.as_known_at ? "as known at" : "current knowledge as of"} {data.as_known_at}.</p>
      <p className="break-words text-sm text-muted">Known as of {data.as_known_at} · generated {data.generated_at} · {data.method_version}. {data.scan_run_id ? `Pinned generation ${data.scan_run_id}.` : "Independent contextual dataset; no scan generation pin."} Historical evidence is selected by availability, not by the earlier event date.</p>
      <p className="text-sm">Coverage: {data.coverage.visible_edges} visible relationships · {data.coverage.verified_issuer_edges} sourced issuer relationships · {data.coverage.sector_hypotheses} sector hypotheses · {data.coverage.withheld} withheld · {data.coverage.expired} expired · {data.coverage.not_yet_effective} not yet effective. {data.coverage.truncated ? "Partial graph — traversal cap reached; unsupported expansion is withheld." : "Coverage describes this bounded query, not all economic exposures."}</p>
      {data.coverage.verified_issuer_edges === 0 && <p className="text-sm text-warn">Zero visible issuer exposures. A sector hypothesis does not establish any company’s exposure or sensitivity.</p>}
      {data.warnings.length > 0 && <div className="rounded border border-warn p-3 text-sm"><h3 className="font-semibold">Coverage and timeliness warnings</h3><ul className="list-disc space-y-1 pl-5">{data.warnings.map((warning, i) => <li key={i} className="break-words">{plain(warning)}</li>)}</ul></div>}
      <div role="region" aria-label="Relationship graph table" tabIndex={0} className="max-w-full overflow-x-auto rounded border border-border">
        <table className="w-full min-w-[640px] text-left text-sm"><caption className="p-3 text-left">Accessible graph: directed relationships, evidence grade and countervailing channels. At most {request.max_hops} hops and {request.max_nodes} vertices. Effect, magnitude and materiality are UNESTIMATED.</caption>
          <thead><tr><th scope="col" className="p-3">From → To / type</th><th scope="col" className="p-3">Grade and mechanism</th><th scope="col" className="p-3">Countervailing channels / evidence</th></tr></thead>
          <tbody>{data.edges.map(edge => <tr key={edge.edge_id} className="border-t border-border"><th scope="row" className="max-w-64 break-words p-3 align-top font-normal"><strong>{label(edge.from_entity)} → {label(edge.to_entity)}</strong><span className="block">{words(edge.type)}</span><span className="block text-xs text-muted">{edge.edge_id} · revision {edge.revision_no}<br />Valid {edge.effective_from} to {edge.effective_to ?? "open"}<br />Available {edge.available_at}</span></th><td className="max-w-80 break-words p-3 align-top"><strong>{edge.relationship_class === "SECTOR_HYPOTHESIS" ? "Sector hypothesis — inference" : (edge.verification_state === "CONTESTED" || edge.conflicts_with.length > 0 || edge.conflict_withheld) ? "Contested issuer relationship — conflicting evidence" : "Source-confirmed issuer relationship"}</strong><p dir="auto">{edge.mechanism}</p><p>Magnitude UNESTIMATED</p>{edge.conflicts_with.length > 0 && <p className="text-warn">Conflicts with: {edge.conflicts_with.join(", ")}</p>}{edge.conflict_withheld && <p className="text-warn">A conflicting relationship or claim exists but is not shown here (withheld by current rights or evidence checks, or outside this query).</p>}</td><td className="max-w-96 break-words p-3 align-top"><p>{edge.countervailing_channels.join(" ") || "No countervailing channel documented; coverage may be incomplete."}</p>{edge.evidence.map((source, i) => <details key={`${source.document_id}:${i}`}><summary className="min-h-11 cursor-pointer py-2 text-accent">Source passage {i + 1}: {source.document_id}</summary><blockquote dir="auto" className="border-l-2 border-border pl-3">{source.passage}</blockquote><p className="text-xs text-muted">Source {source.source_id} · document revision {source.document_revision} · span {source.span_start}–{source.span_end} · claims {edge.source_claim_ids.join(", ")}</p></details>)}{edge.source_links.map((href, i) => <a key={`${href}:${i}`} href={href} target="_blank" rel="noopener noreferrer" className="block min-h-11 break-all py-2 text-accent underline">Open cleared source {i + 1} (new tab)</a>)}{edge.evidence.length === 0 && <p>No issuer filing evidence: general scenario only.</p>}{edge.evidence.length > 0 && edge.source_links.length === 0 && <p>External source link unavailable or withheld; passage shown under current fixture rights.</p>}</td></tr>)}</tbody>
        </table>
      </div>
      <section aria-label="Transmission paths" className="space-y-2"><h3 className="font-semibold">First- and second-hop paths</h3><p className="text-sm text-muted">A plausible economic channel is an auditable scenario hypothesis. Directional channels do not estimate share-price impact.</p>{data.paths.length ? <ol className="list-decimal space-y-3 pl-5">{data.paths.map((path, i) => <li key={i} className="break-words text-sm"><strong>{words(path.grade)}</strong>{path.grade === "COMPOSED_FROM_CONFIRMED_EDGES" && <p className="text-muted">Each relationship is sourced on its own; no source states the chain itself.</p>}{path.grade === "SHARED_ENTITY_ONLY" && <p className="text-muted">These sourced relationships only share an entity or point in different directions; this is not a transmission from the starting point.</p>}{path.grade === "SCENARIO_HYPOTHESIS" && <p className="text-warn">At least one step is an unsourced sector hypothesis or is contested: this path is a scenario, not an established exposure.</p>}<ol className="list-[lower-alpha] pl-5">{path.steps.map(step => { const edge = data.edges.find(e => e.edge_id === step.edge_id)!; return <li key={step.edge_id} dir="auto">{label(edge.from_entity)} → {label(edge.to_entity)} <em>({stepClass(edge)}{step.direction === "REVERSE" ? ", traversed against its stated direction" : ""})</em></li>; })}</ol><p>Known at {path.known_at}. Effect UNESTIMATED · materiality UNESTIMATED.</p><p>Unknowns: {path.unknowns.join("; ") || "No additional unknowns documented; economic impact remains unestimated."}</p></li>)}</ol> : <p className="text-sm">No supported transmission paths. Expanding a graph cannot invent issuer exposures.</p>}</section>
      {data.macro_observations.length > 0 && <div role="region" aria-label="Macro release vintages" tabIndex={0} className="max-w-full overflow-x-auto rounded border border-border"><table className="w-full min-w-[600px] text-left text-sm"><caption className="p-3 text-left">Macro observations retain their original units and release vintage. Values with different units or FX bases are not combined.</caption><thead><tr><th scope="col" className="p-3">Series / period</th><th scope="col" className="p-3">Exact value / unit</th><th scope="col" className="p-3">Availability / vintage</th></tr></thead><tbody>{data.macro_observations.map(m => <tr key={m.observation_id} className="border-t border-border"><th scope="row" className="break-words p-3 align-top font-normal">{m.series_id}<br />{m.period} · {m.geography}</th><td className="break-words p-3 align-top">{m.value} {m.unit}<br />Index base {m.index_base ?? "not applicable"}<br />{words(m.quality)}</td><td className="break-words p-3 align-top">Available {m.available_at}<br />Published {m.published_at}<br />Observed {m.observed_at}<br />{m.release_vintage} · {words(m.clock_basis)}<br />Benchmark {words(m.benchmark_state)} ({m.benchmark_session ?? "none"})<details><summary className="min-h-11 cursor-pointer py-2 text-accent">Macro source passage</summary><blockquote>{m.evidence.passage}</blockquote><p>Source {m.source_id} · rights {m.rights_id} · document {m.evidence.document_id}</p></details></td></tr>)}</tbody></table></div>}
      <p className="break-words text-sm text-muted">{data.limitations.join(" ")}</p>
    </>}
  </section>;
}
