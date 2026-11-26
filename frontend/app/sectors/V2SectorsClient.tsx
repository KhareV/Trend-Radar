"use client";

import PersonalSectors from "@/components/v2/PersonalSectors";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import MarketIntelligencePanel from "@/components/MarketIntelligencePanel";
import { useReportProvenance } from "@/components/ProvenanceRibbon";
import { createResolver } from "@/lib/v2/resolver";
import type { ResolverResult } from "@/lib/v2/contracts";
import RelationshipBridge from "@/components/v2/RelationshipBridge";

export default function V2SectorsClient() {
  const resolver = useMemo(() => createResolver(), []);
  const [result, setResult] = useState<ResolverResult | null>(null);
  const [busy, setBusy] = useState(false);
  const requestEpoch = useRef(0);
  const report = useReportProvenance();
  const onRightsBlocked = useCallback(() => {
    requestEpoch.current++;
    resolver.revokeRights();
    setBusy(false);
    setResult({ mode: "RIGHTS_BLOCKED", generation: null, as_of: null, source_fetched_at: null, manifest_verified: false, quality_reasons: ["Market intelligence rights were revoked."], scan_run_id: null });
  }, [resolver]);
  useEffect(() => { report(result); }, [report, result]);
  const refresh = useCallback(async () => {
    const epoch = ++requestEpoch.current;
    setBusy(true);
    try { const next = await resolver.resolveLeaderboard(); if (requestEpoch.current === epoch) setResult(next); }
    finally { if (requestEpoch.current === epoch) setBusy(false); }
  }, [resolver]);
  useEffect(() => { void refresh(); }, [refresh]);
  return <div className="space-y-5">
    <div className="flex flex-wrap items-start justify-between gap-3"><div><h1 className="text-2xl font-semibold">Sector intelligence</h1><p className="mt-1 text-sm text-muted">{result?.generation?.envelope.rights_mode === "OWNER_PERSONAL_LOCAL" ? "Your saved scan · real data, personal local use" : "Pinned synthetic generation · classification and coverage disclosed"}</p></div><button type="button" onClick={() => void refresh()} disabled={busy} className="min-h-11 rounded border border-border px-4 disabled:opacity-50">{busy ? "Checking generation…" : "Retry sector source"}</button></div>
    {result?.generation?.envelope.rights_mode === "OWNER_PERSONAL_LOCAL" ? <PersonalSectors rows={result.generation.envelope.data.items} /> : process.env.NEXT_PUBLIC_TR_PERSONAL_STOCKS === "1" ? <p className="text-sm text-muted">{result ? `${result.quality_reasons.join(" · ") || "Your saved scan is not available."}` : "Loading your saved scan…"}</p> : <MarketIntelligencePanel result={result} sectorsOnly onRightsBlocked={onRightsBlocked} />}
    <RelationshipBridge asKnown={result?.generation?.envelope.published_at} scanRunId={result?.generation?.envelope.scan_run_id} manifest={result?.generation?.envelope.manifest_sha256} />
  </div>;
}
