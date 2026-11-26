"use client";

import { useEffect, useMemo, useState } from "react";
import type { ApiEnvelope, ServingItem } from "@/lib/v2/contracts";
import type { EvidenceEnvelope, EvidenceMode } from "@/lib/v2/evidence";
import { canonical } from "@/lib/v2/validation";
import { parseResearch, type ResearchEnvelope } from "@/lib/v2/research";
import EvidenceView from "@/components/v2/EvidenceView";
import ResearchTabs from "./ResearchTabs";
import RelationshipBridge from "@/components/v2/RelationshipBridge";
import MonitorBridge from "@/components/monitor/MonitorBridge";
import { EvidencePanel, EventsPanel, FinancialsPanel, GovernancePanel, RiskPanel, UnavailableResearch, WhyNowPanel } from "./ResearchPanels";

type Scope = "STANDALONE" | "CONSOLIDATED";
type State = { key: string; status: "loading" | "ready" | "unavailable"; data: ResearchEnvelope | null; reason: string };
const BASE = "/api/v2";

export default function ResearchWorkspace({ row, envelope, mode, reason, generation, onRetry, busy, onStatus }: {
  row: ServingItem; envelope: EvidenceEnvelope | null; mode: EvidenceMode; reason: string | null;
  generation: ApiEnvelope<unknown>; onRetry: () => void; busy: boolean; onStatus?: (status: string) => void;
}) {
  const [scope, setScope] = useState<Scope>("CONSOLIDATED");
  const [asKnown, setAsKnown] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [state, setState] = useState<State>({ key: "", status: "loading", data: null, reason: "" });
  const issuer = envelope?.data.identity.issuer_id ?? null;
  const key = `${issuer ?? "unresolved"}|${row.listing_id}|${generation.scan_run_id}|${generation.manifest_sha256}|${scope}|${asKnown}|${refresh}|${mode}`;
  const time = useMemo(() => {
    if (!asKnown) return null;
    const parsed = Date.parse(`${asKnown}:00Z`);
    return Number.isFinite(parsed) ? new Date(parsed).toISOString() : "INVALID";
  }, [asKnown]);

  useEffect(() => {
    if (!envelope || mode !== "LIVE" || !issuer) return;
    if (time === "INVALID") return;
    const controller = new AbortController();
    let active = true, timedOut = false;
    const params = new URLSearchParams({ listing_id: row.listing_id, scan_run_id: generation.scan_run_id, manifest_sha256: generation.manifest_sha256, consolidation: scope });
    if (time) params.set("as_known_at", time);
    const timer = window.setTimeout(() => { timedOut = true; controller.abort(); }, 5000);
    void fetch(`${BASE}/issuers/${encodeURIComponent(issuer)}/research?${params}`, { cache: "no-store", signal: controller.signal })
      .then(async response => {
        if (!response.ok) {
          const body = await response.json().catch(() => null) as { detail?: { code?: string } } | null;
          const code = body?.detail?.code;
          throw new Error(response.status === 403 ? `Context rights or fixture access are blocked${code ? ` (${code})` : ""}.` :
            response.status === 404 ? `No issuer research is available${code ? ` (${code})` : ""}.` : `The issuer research service is unavailable${code ? ` (${code})` : ""}.`);
        }
        const parsed = parseResearch(await response.json(), { issuer_id: issuer, listing_id: row.listing_id, scan_run_id: generation.scan_run_id,
          manifest_sha256: generation.manifest_sha256, consolidation: scope, ...(time ? { as_known_at: time } : {}) });
        if (canonical(parsed.technical) !== canonical(envelope)) throw new Error("The research and technical evidence disagree about the pinned generation.");
        return parsed;
      })
      .then(data => { if (active && !controller.signal.aborted) setState({ key, status: "ready", data, reason: "" }); })
      .catch(error => { if (active && (!controller.signal.aborted || timedOut)) setState({ key, status: "unavailable", data: null,
        reason: timedOut ? "The issuer research request timed out. Refresh context to retry." : error instanceof Error ? error.message : "Invalid research response." }); })
      .finally(() => window.clearTimeout(timer));
    return () => { active = false; controller.abort(); window.clearTimeout(timer); };
  }, [envelope, mode, issuer, time, key, row.listing_id, generation.scan_run_id, generation.manifest_sha256, scope]);

  const technical = <EvidenceView row={row} envelope={envelope} mode={mode} reason={reason} generation={generation} onRetry={onRetry} busy={busy} />;
  const unavailable = !envelope || mode !== "LIVE" ? "Company context is absent from offline snapshots and unavailable without live, rights-cleared issuer evidence." :
    !issuer ? "The issuer identity is unresolved; a listing symbol cannot be guessed into a company." :
    time === "INVALID" ? "Enter a valid UTC date and time." :
    state.key !== key || state.status === "loading" ? "Checking the current issuer evidence and rights…" : state.reason;
  const research = state.key === key && state.status === "ready" ? state.data : null;
  useEffect(() => { onStatus?.(research ? `Live · ${research.facts.length} facts, ${research.events.length} events · as known ${research.as_known_at}` : unavailable); }, [onStatus, research, unavailable]);
  const fallback = <UnavailableResearch reason={unavailable} />;
  const panels = {
    technical: <div className="space-y-4"><MonitorBridge entries={[{ ticker: row.ticker, listing_id: row.listing_id }]} label={`Monitor ${row.ticker}`} />{research ? <><WhyNowPanel research={research} /><RelationshipBridge entity={`issuer:${research.issuer_id}`} asKnown={research.as_known_at} scanRunId={generation.scan_run_id} manifest={generation.manifest_sha256} /></> : fallback}{technical}</div>,
    financials: research ? <FinancialsPanel research={research} /> : fallback,
    events: research ? <EventsPanel research={research} /> : fallback,
    governance: research ? <GovernancePanel research={research} /> : fallback,
    risk: research ? <RiskPanel research={research} /> : <div className="space-y-3">{fallback}{technical}</div>,
    evidence: research ? <EvidencePanel research={research} /> : <div className="space-y-3">{fallback}{technical}</div>,
  };
  return <div className="space-y-4">
    <header className="rounded border border-border bg-surface p-4">
      <h1 className="text-xl font-semibold">Company research · {row.ticker}</h1>
      <p className="break-words [overflow-wrap:anywhere] text-sm text-muted">Issuer {issuer ?? "unresolved"} · selected listing {row.listing_id} · generation {generation.scan_run_id} · price session {generation.as_of_session_date} · method {generation.method_version}. Financial disclosures are issuer-level; prices are listing-level.</p>
      <p className="text-sm text-muted">Synthetic-fixture research only. Context uses current rights and is never included in an offline snapshot. Financial and event evidence does not change legacy_v1.</p>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-sm">Statement scope
          <select value={scope} onChange={event => setScope(event.target.value as Scope)} className="min-h-11 rounded border border-border bg-surface-2 px-3"><option value="CONSOLIDATED">Consolidated</option><option value="STANDALONE">Standalone</option></select></label>
        <label className="flex min-w-0 max-w-full flex-col gap-1 text-sm">Context known as of (UTC)
          <input type="datetime-local" value={asKnown} onChange={event => setAsKnown(event.target.value)} className="min-h-11 min-w-0 max-w-full rounded border border-border bg-surface-2 px-3" /></label>
        <button type="button" onClick={() => setAsKnown("")} className="min-h-11 rounded border border-border px-3 text-sm">Use generation publication</button>
        <button type="button" onClick={() => { setState({ key: "", status: "loading", data: null, reason: "" }); setRefresh(value => value + 1); }} className="min-h-11 rounded border border-border px-3 text-sm">Refresh context and rights</button>
      </div>
      <p role="status" aria-live="polite" className="mt-2 text-sm">{research ? `Issuer research ready; ${research.facts.length} facts, ${research.events.length} events, as known ${research.as_known_at}.` : unavailable}</p>
    </header>
    <ResearchTabs panels={panels} />
    {research && <p className="text-sm text-muted">{research.limitations.join(" ")}</p>}
  </div>;
}
