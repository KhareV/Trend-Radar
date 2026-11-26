"use client";

import { createContext, useCallback, useContext, useState } from "react";
import { usePathname } from "next/navigation";
import type { ResolverResult } from "@/lib/v2/contracts";
import { useOfflineStatus } from "@/lib/offline";

/** State of the page-level evidence/comparison request, reported separately from the generation source it was pinned to. */
export interface EvidenceStatus { label: "Evidence" | "Comparison" | "Context"; text: string }
type Report = (result: ResolverResult | null, evidence?: EvidenceStatus | null) => void;
const Context = createContext<Report>(() => {});

export function ProvenanceProvider({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [reported, setReported] = useState<{ path: string; value: ResolverResult | null; evidence: EvidenceStatus | null } | null>(null);
  const report = useCallback<Report>((value, evidence) => setReported({ path: pathname, value, evidence: evidence ?? null }), [pathname]);
  const current = reported?.path === pathname ? reported.value : null;
  const evidence = reported?.path === pathname ? reported.evidence : null;
  return <Context.Provider value={report}>
    <ProvenanceRibbon result={current} evidence={evidence} path={pathname} />
    {children}
  </Context.Provider>;
}

export function useReportProvenance(): Report { return useContext(Context); }

function ProvenanceRibbon({ result, evidence, path }: { result: ResolverResult | null; evidence: EvidenceStatus | null; path: string }) {
  const { source } = useOfflineStatus();
  const evidenceRoute = process.env.NEXT_PUBLIC_TR_V2_EVIDENCE === "1" && (path === "/compare" || path.startsWith("/stock/"));
  const contextRoute = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_CONTEXT === "1" && path === "/sources";
  if (path === "/ops") return <aside aria-label="Data provenance" className="border-b border-border bg-surface-2 px-4 py-2 text-sm text-text-dim">
    <div className="mx-auto flex max-w-screen-2xl flex-wrap gap-x-5 gap-y-1 [overflow-wrap:anywhere] [&>span]:min-w-0">
      <span><strong className="text-text">Source:</strong> Local fixture operational health</span>
      <span><strong className="text-text">Market data:</strong> not used on this page</span>
      <span><strong className="text-text">Scope:</strong> infrastructure only · no predictive validation</span>
    </div>
  </aside>;
  if (contextRoute) return <aside aria-label="Data provenance" className="border-b border-border bg-surface-2 px-4 py-2 text-sm text-text-dim">
    <div className="mx-auto flex max-w-screen-2xl flex-wrap gap-x-5 gap-y-1 [overflow-wrap:anywhere] [&>span]:min-w-0">
      <span><strong className="text-text">Source:</strong> Context sources API · synthetic fixtures only</span>
      <span><strong className="text-text">Status:</strong> {evidence?.text ?? "Checking…"}</span>
      <span><strong className="text-text">Market data:</strong> not used on this page</span>
    </div>
  </aside>;
  const isV2Route = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && (path === "/" || path === "/sectors" || evidenceRoute);
  // Personal workstation (launcher flag): one plain line instead of five "Unverified" fields. The facts are unchanged: a saved scan, not live prices, source terms undocumented.
  if (process.env.NEXT_PUBLIC_TR_PERSONAL === "1" && !isV2Route) return <aside aria-label="Data provenance" className="border-b border-border bg-surface-2 px-4 py-1.5 text-xs text-text-dim">
    <div className="mx-auto max-w-screen-2xl">{process.env.NEXT_PUBLIC_TR_DATA_SOURCE === "v2" ? "Real NSE data from your own scan, not live prices · prices are provider-adjusted · personal local viewing only (the data source's terms are undocumented) · not investment advice" : "Saved scan, not live prices · personal local viewing only (data source terms are undocumented) · not investment advice"}</div>
  </aside>;
  const envelope = isV2Route ? result?.generation?.envelope : null;
  const mode = isV2Route ? (result?.mode ?? "CHECKING") : source === "cache" ? "LEGACY CACHE · generation unverified" : source === "snapshot" ? "LEGACY SNAPSHOT · rights unverified" : "UNVERIFIED";
  const coverage = envelope ? `${envelope.quality.accounted_count}/${envelope.quality.expected_count} accounted · ${envelope.quality.eligible_count} eligible` : "Unverified";
  return <aside aria-label="Data provenance" className="border-b border-border bg-surface-2 px-4 py-2 text-sm text-text-dim">
    <div className={`mx-auto max-w-screen-2xl gap-x-5 gap-y-1 [overflow-wrap:anywhere] [&>span]:min-w-0 ${isV2Route ? "grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 [&>span]:min-h-10" : "flex flex-wrap"}`}>
      <span><strong className="text-text">{evidenceRoute ? "Generation source" : "Source"}:</strong> {mode}{isV2Route ? (envelope?.rights_mode === "OWNER_PERSONAL_LOCAL" || (!envelope && process.env.NEXT_PUBLIC_TR_PERSONAL_STOCKS === "1") ? " · your saved scan (real data, personal local use)" : " · synthetic fixture") : " · v1 data"}</span>
      {evidenceRoute && <span><strong className="text-text">{evidence?.label ?? "Evidence"}:</strong> {evidence?.text ?? "Checking…"}</span>}
      <span><strong className="text-text">Market session:</strong> {envelope?.as_of_session_date ?? "Unknown"}</span>
      <span><strong className="text-text">Generation:</strong> {envelope?.scan_run_id ?? "Unverified"}</span>
      <span><strong className="text-text">Coverage:</strong> {coverage}</span>
      <span><strong className="text-text">Method:</strong> {envelope?.method_version ?? "legacy_v1 (unverified run)"}</span>
      {isV2Route && <span><strong className="text-text">Published:</strong> {envelope ? `${envelope.published_at} UTC` : "Unverified"}</span>}
    </div>
  </aside>;
}
