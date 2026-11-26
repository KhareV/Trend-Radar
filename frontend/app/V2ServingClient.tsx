"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createResolver } from "@/lib/v2/resolver";
import { RIGHTS_KEY } from "@/lib/v2/contracts";
import { selectLeaderboardRows } from "@/lib/v2/semantics";
import type { CompleteGeneration, LeaderboardParams, ResolverResult, ServingItem } from "@/lib/v2/contracts";
import { useReportProvenance } from "@/components/ProvenanceRibbon";
import { fmtNum, fmtPrice } from "@/lib/format";
import MarketIntelligencePanel from "@/components/MarketIntelligencePanel";
import AdvancedScreener from "@/components/AdvancedScreener";
import type { MarketIntelligenceEnvelope } from "@/lib/v2/marketIntelligence";

const labels = {
  LIVE: "Live API · synthetic fixtures", STALE_CACHE: "Offline · verified cached generation",
  STATIC_SNAPSHOT: "Offline · verified static snapshot", PARTIAL: "Partial generation · data withheld",
  NO_DATA: "Data unavailable", RIGHTS_BLOCKED: "Data rights blocked",
};

export default function V2ServingClient({ snapshotGeneration = null }: { snapshotGeneration?: CompleteGeneration | null }) {
  const resolver = useMemo(() => createResolver({ snapshotGeneration }), [snapshotGeneration]);
  const [result, setResult] = useState<ResolverResult | null>(null);
  const personalData = result?.generation?.envelope.rights_mode === "OWNER_PERSONAL_LOCAL";
  const hideAnalytics = personalData || process.env.NEXT_PUBLIC_TR_PERSONAL_STOCKS === "1";      // in the saved-scan interface those panels never apply, so they never flash while loading      // the owner's own saved scan (personal workstation): real data, honestly labelled
  const [busy, setBusy] = useState(false);
  const [params, setParams] = useState<LeaderboardParams>({});
  const [query, setQuery] = useState("");
  const [pageIndex, setPageIndex] = useState(0);
  const [selected, setSelected] = useState<{ id: string; mode: string; stock: ServingItem | null } | null>(null);
  const [sectorId, setSectorId] = useState<string | null>(null);
  const [marketData, setMarketData] = useState<MarketIntelligenceEnvelope | null>(null);
  const generationRequest = useRef(0);
  const stockRequest = useRef(0);
  const reportProvenance = useReportProvenance();
  useEffect(() => {
    const sector = new URLSearchParams(window.location.search).get("sector");
    const pinnedSector = new URLSearchParams(window.location.search).get("sector_id");
    if (sector) setParams(previous => ({ ...previous, sector }));
    if (pinnedSector) setSectorId(pinnedSector);
  }, []);
  const onMarketRightsBlocked = useCallback(() => {
    generationRequest.current++;
    stockRequest.current++;
    resolver.revokeRights();
    setBusy(false);
    setResult({ mode: "RIGHTS_BLOCKED", generation: null, as_of: null, source_fetched_at: null, manifest_verified: false, quality_reasons: ["Market intelligence rights were revoked; a complete authorized live generation is required."], scan_run_id: null });
    setSelected(null);
    setMarketData(null);
  }, [resolver]);
  useEffect(() => {
    // A denial recorded by another tab must stop this tab's cached/offline use too.
    const onStorage = (event: StorageEvent) => {
      if (event.key !== RIGHTS_KEY || event.newValue == null) return;
      generationRequest.current++;
      stockRequest.current++;
      resolver.acknowledgeRevocation();
      setBusy(false);
      setResult({ mode: "RIGHTS_BLOCKED", generation: null, as_of: null, source_fetched_at: null, manifest_verified: false, quality_reasons: ["Data rights were revoked in another tab; a successful live validation is required."], scan_run_id: null });
      setSelected(null);
      setMarketData(null);
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [resolver]);
  useEffect(() => { reportProvenance(result); }, [reportProvenance, result]);
  const refresh = useCallback(async () => {
    const request = ++generationRequest.current;
    stockRequest.current++;
    setBusy(true);
    setSelected(null);
    setPageIndex(0);
    try {
      const next = await resolver.resolveLeaderboard();
      if (generationRequest.current === request) setResult(next);
    } finally {
      if (generationRequest.current === request) setBusy(false);
    }
  }, [resolver]);
  useEffect(() => { void refresh(); }, [refresh]);
  const pinnedSector = sectorId && marketData && result?.generation && marketData.scan_run_id === result.scan_run_id && marketData.manifest_sha256 === result.generation.envelope.manifest_sha256 ? marketData.data.sectors.find(sector => sector.sector_id === sectorId) : null;
  const matchingRows = result?.generation ? selectLeaderboardRows(result.generation.envelope.data.items, params).filter(row => {
    const text = query.trim().toLocaleLowerCase();
    return (!sectorId || !!pinnedSector?.listing_ids.includes(row.listing_id)) && (!text || row.ticker.toLocaleLowerCase().includes(text) || row.listing_id.toLocaleLowerCase().includes(text) || (row.name ?? "").toLocaleLowerCase().includes(text));
  }) : [];
  const pageSize = 100;
  const rows = matchingRows.slice(pageIndex * pageSize, (pageIndex + 1) * pageSize);
  function changeParams(changes: Partial<LeaderboardParams>) {
    if (changes.sector !== undefined) setSectorId(null);
    setParams(previous => ({ ...previous, ...changes }));
    setPageIndex(0);
  }
  const sectors = [...new Set(result?.generation?.envelope.data.items.map(row => row.sector).filter((sector): sector is string => !!sector) ?? [])].sort();

  async function inspect(listing: string) {
    const generation = result?.generation;
    if (!generation) return;
    const currentGenerationRequest = generationRequest.current;
    const currentStockRequest = ++stockRequest.current;
    setSelected({ id: listing, mode: "Loading pinned stock", stock: null });
    const response = await resolver.resolveStock(generation, listing);
    if (response.mode === "RIGHTS_BLOCKED") {
      setResult({ mode: "RIGHTS_BLOCKED", generation: null, as_of: null, source_fetched_at: null, manifest_verified: false, quality_reasons: ["Generation rights were revoked. Retry requires successful live validation."], scan_run_id: null });
      setSelected(null);
      return;
    }
    if (currentGenerationRequest !== generationRequest.current || currentStockRequest !== stockRequest.current) return;
    setSelected(current => current?.id === listing ? { id: listing, ...response } : current);
  }

  return <div className="space-y-8">{hideAnalytics ? <p className="rounded border border-border bg-surface p-3 text-sm text-muted">Market breadth, benchmark and the rule screener are switched off for your saved scan: they only run on rights-cleared data. Everything below is your real saved data.</p> : <MarketIntelligencePanel result={result} onData={setMarketData} onRightsBlocked={onMarketRightsBlocked} />}{!hideAnalytics && <AdvancedScreener result={result} onRightsBlocked={onMarketRightsBlocked} onInspect={listing => void inspect(listing)} />}<section id="discover" className="space-y-5" aria-label="Generation serving">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h1 className="text-2xl font-semibold">{personalData ? "Your stocks" : "Generation leaderboard"}</h1><p className="mt-1 text-sm text-muted">{personalData ? "Your saved scan of NSE stocks · real data, personal local use only · not live prices · educational research" : "Private synthetic fixture preview · P05 · educational research"}</p></div>
      <button type="button" disabled={busy} onClick={() => void refresh()} className="min-h-11 rounded border border-border px-4 py-2 disabled:opacity-50">{busy ? "Checking sources…" : "Retry live source"}</button>
    </div>
    <div role="status" aria-live="polite" className="break-words rounded border border-border bg-surface p-4 text-sm">
      <p className="font-semibold">{result ? (personalData && result.mode === "LIVE" ? "Local API · your saved scan (real data, personal local use)" : labels[result.mode]) : "Checking generation…"}</p>
      {result?.generation && <>
        <p className="mt-2">Session {result.as_of} · published {result.generation.envelope.published_at} (UTC)</p>
        <p>Generation {result.scan_run_id} · method {result.generation.envelope.method_version}</p>
        <p>{result.generation.envelope.quality.accounted_count}/{result.generation.envelope.quality.expected_count} listings accounted for · {result.generation.envelope.quality.eligible_count} eligible</p>
        <p>Source fetched {result.source_fetched_at} · manifest verified</p>
      </>}
      {result && result.mode !== "LIVE" && <p className="mt-2">{result.quality_reasons.join(" · ")}</p>}
      {result?.mode === "STALE_CACHE" && <p className="mt-2">Cached publication time is preserved. This view does not claim current market freshness.</p>}
    </div>
    {result?.generation && <>
      {sectorId && <p aria-live="polite" className="text-sm text-muted">{pinnedSector ? `Pinned sector ${pinnedSector.name} (${pinnedSector.sector_id}) · ${pinnedSector.listing_ids.length} classified listings` : "Pinned sector classification is loading or unavailable; no listing is inferred from an unversioned sector name."}</p>}
      <div className="flex flex-wrap gap-4 rounded border border-border p-3 text-sm">
        <label>Search listings<input type="search" value={query} onChange={event => { setQuery(event.target.value); setPageIndex(0); }} placeholder="Ticker, listing or name" className="ml-2 min-h-11 min-w-0 rounded border border-border bg-surface px-2" /></label>
        <label>Sector<select className="ml-2 rounded bg-surface p-2" value={params.sector ?? ""} onChange={event => changeParams({ sector: event.target.value || undefined })}><option value="">All sectors</option>{sectors.map(sector => <option key={sector}>{sector}</option>)}</select></label>
        <label>Trend template<select className="ml-2 rounded bg-surface p-2" value={params.trend_template == null ? "all" : String(params.trend_template)} onChange={event => changeParams({ trend_template: event.target.value === "all" ? undefined : event.target.value === "true" })}><option value="all">Any availability</option><option value="true">Passed</option><option value="false">Explicitly false</option></select></label>
        <label>Sort<select className="ml-2 rounded bg-surface p-2" value={params.sort_by ?? "composite_score"} onChange={event => changeParams({ sort_by: event.target.value as LeaderboardParams["sort_by"] })}><option value="composite_score">Composite score</option><option value="rs_rank">Relative strength</option><option value="last_price">Price</option></select></label>
        <label>Order<select className="ml-2 rounded bg-surface p-2" value={params.order ?? "desc"} onChange={event => changeParams({ order: event.target.value as "asc" | "desc" })}><option value="desc">Descending</option><option value="asc">Ascending</option></select></label>
      </div>
      <p className="text-sm text-muted" aria-live="polite">Showing {matchingRows.length ? pageIndex * pageSize + 1 : 0}–{Math.min((pageIndex + 1) * pageSize, matchingRows.length)} of {matchingRows.length} matching listings · {result.generation.envelope.quality.eligible_count} eligible · 100 per page · null values shown as —</p>
      <nav aria-label="Leaderboard pages" className="flex flex-wrap items-center gap-3 text-sm">
        <button className="rounded border border-border px-3 py-2 disabled:opacity-50" disabled={pageIndex === 0} onClick={() => setPageIndex(previous => previous - 1)}>Previous page</button>
        <span>Page {pageIndex + 1} of {Math.max(1, Math.ceil(matchingRows.length / pageSize))}</span>
        <button className="rounded border border-border px-3 py-2 disabled:opacity-50" disabled={(pageIndex + 1) * pageSize >= matchingRows.length} onClick={() => setPageIndex(previous => previous + 1)}>Next page</button>
      </nav>
      {rows.length ? <div role="region" aria-label="Complete generation leaderboard, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border"><table className="w-full min-w-[620px] text-left text-sm"><caption className="sr-only">{personalData ? "Stocks from your saved scan" : "Synthetic listings"} from one complete generation; scores are points out of 100 and prices are INR</caption><thead><tr className="border-b border-border"><th scope="col" className="p-3">Listing</th>{personalData && <th scope="col" className="p-3">Sector</th>}<th scope="col" className="p-3 text-right">Composite / 100</th><th scope="col" className="p-3 text-right">RS rank</th><th scope="col" className="p-3 text-right">Price (INR)</th>{personalData && <><th scope="col" className="p-3 text-center">Trend</th><th scope="col" className="p-3 text-center">VCP</th></>}</tr></thead><tbody>{rows.map(row => <tr key={row.listing_id} className="border-b border-border"><th scope="row" className="p-3 font-normal">{personalData ? <Link className="inline-flex min-h-11 items-center text-accent underline" href={`/stock/${encodeURIComponent(row.listing_id)}`}>{row.ticker}</Link> : <button type="button" className="min-h-11 text-accent underline" onClick={() => void inspect(row.listing_id)}>{row.ticker}</button>}<span className="block break-all text-xs text-muted">{personalData ? (row.name ?? row.listing_id) : row.listing_id}</span></th>{personalData && <td className="p-3 text-xs">{row.sector ?? "—"}</td>}<td className="p-3 text-right tabular-nums">{fmtNum(row.composite_score ?? null, 1)}</td><td className="p-3 text-right tabular-nums">{fmtNum(row.rs_rank ?? null, 0)}</td><td className="p-3 text-right tabular-nums">{fmtPrice(row.last_price ?? null)}</td>{personalData && <><td className="p-3 text-center">{row.trend_template_pass == null ? "—" : row.trend_template_pass ? "✓" : "–"}</td><td className="p-3 text-center">{row.vcp_detected == null ? "—" : row.vcp_detected ? "✓" : "–"}</td></>}</tr>)}</tbody></table></div> : <p>{sectorId && !pinnedSector ? "Pinned sector membership is unavailable; no listings are inferred from legacy sector names." : "No eligible listings match these filters."}</p>}
      {selected && <div className="break-words rounded border border-border p-4" aria-live="polite"><h2 className="font-semibold">Stock evidence · {selected.id}</h2><p className="text-sm">{selected.mode} · pinned generation {result.scan_run_id}</p>{process.env.NEXT_PUBLIC_TR_V2_EVIDENCE === "1" ? <p className="mt-1 flex flex-wrap gap-4 text-sm"><Link className="inline-flex min-h-11 items-center text-accent underline" href={`/stock/${encodeURIComponent(selected.id)}`}>Open full evidence</Link><Link className="inline-flex min-h-11 items-center text-accent underline" href={`/compare?ids=${encodeURIComponent(selected.id)}`}>Compare</Link></p> : null}{selected.stock ? <p className="mt-2">{selected.stock.name ?? selected.stock.ticker} · composite {fmtNum(selected.stock.composite_score ?? null, 1)} / 100 · price {fmtPrice(selected.stock.last_price ?? null)}</p> : <p className="mt-2">Stock evidence is unavailable until a verified response from this generation is available.</p>}</div>}
    </>}
  </section></div>;
}
