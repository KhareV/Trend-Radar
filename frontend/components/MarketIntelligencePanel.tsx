"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import type { ResolverResult } from "@/lib/v2/contracts";
import { fetchMarketIntelligence, MarketRightsError, type BreadthObservation, type MarketIntelligenceEnvelope } from "@/lib/v2/marketIntelligence";
import { fmtNum } from "@/lib/format";

const metricNames: Record<string, string> = {
  ADVANCERS: "Advancers", DECLINERS: "Decliners", ABOVE_MA50: "Above 50-session average",
  ABOVE_MA200: "Above 200-session average", HIGH_52W: "At 52-week high",
  LOW_52W: "At 52-week low", VOLUME_PARTICIPATION: "Above prior 20-session volume",
};

function Metric({ row }: { row: BreadthObservation }) {
  const label = metricNames[row.metric] ?? row.metric;
  const shown = row.value == null ? "Unavailable" : `${(row.value * 100).toFixed(1)}%`;
  return <li className="rounded-lg border border-border bg-surface p-4">
    <div className="flex flex-wrap items-baseline justify-between gap-2"><strong className="text-sm text-text">{label}</strong><span className="font-semibold tabular-nums text-text">{shown}</span></div>
    <p className="mt-1 text-xs text-muted">{row.numerator} / {row.denominator} eligible observations · {row.excluded_count} excluded</p>
    {row.value != null && <div role="progressbar" aria-label={label} aria-valuenow={Math.round(row.value * 1000) / 10} aria-valuemin={0} aria-valuemax={100} className="mt-3 h-2 overflow-hidden rounded bg-surface-3"><div className="h-full bg-accent" style={{ width: `${row.value * 100}%` }} /></div>}
    {row.reasons.length > 0 && <p className="mt-2 text-xs text-muted">{row.reasons.join(" · ")}</p>}
    {Object.keys(row.excluded_reasons).length > 0 && <details className="mt-2 text-xs text-muted"><summary className="min-h-11 cursor-pointer py-2">Why observations were excluded</summary><ul>{Object.entries(row.excluded_reasons).map(([reason, count]) => <li key={reason}>{reason}: {count}</li>)}</ul></details>}
  </li>;
}

/** Keep the same semantic sections during checks and outages without fabricating observations. */
function UnverifiedDetails({ reason, sectorsOnly }: { reason: string; sectorsOnly: boolean }) {
  return <div className="space-y-5" aria-label="Market measurements unavailable">
    <div className="rounded border border-border bg-surface p-4 text-sm text-muted"><p>Market summary: {reason}</p><p>Coverage, regime, benchmark and export: unmeasured.</p></div>
    {!sectorsOnly && <div><h3 className="mb-2 text-lg font-medium">Breadth</h3><ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{Object.entries(metricNames).map(([key, label]) => <li key={key} className="rounded-lg border border-border bg-surface p-4"><div className="flex flex-wrap items-baseline justify-between gap-2"><strong className="text-sm">{label}</strong><span className="font-semibold">Unmeasured</span></div><p className="mt-1 text-xs text-muted">No verified eligible observations.</p></li>)}</ul></div>}
    <div className="space-y-2 rounded border border-border p-3 text-sm text-muted"><p>Comparable generation: unverified. No numeric change is shown.</p><div role="region" aria-label="Unavailable comparable breadth changes" tabIndex={0} className="overflow-x-auto"><p>Paired observations and change are unavailable until both generations are verified.</p><ul className="min-w-[550px]">{Object.entries(metricNames).map(([key, label]) => <li key={key} className="border-t border-border p-2">{label}: no verified paired observation or change.</li>)}</ul></div></div>
    <div id="sector-intelligence"><h3 className="mb-2 text-lg font-medium">Sectors</h3><p className="mb-3 text-sm text-muted">Sector classification and rates are unverified.</p><div role="region" aria-label="Unavailable sector intelligence" className="rounded border border-border p-3 text-sm text-muted"><p>No sector measurement is displayed without a verified pinned response.</p><p>Members, score, relative strength, 20-session risk and turnover: unmeasured.</p></div></div>
  </div>;
}

export default function MarketIntelligencePanel({ result, sectorsOnly = false, onData, onRightsBlocked }: { result: ResolverResult | null; sectorsOnly?: boolean; onData?: (data: MarketIntelligenceEnvelope | null) => void; onRightsBlocked?: () => void }) {
  const [storedData, setData] = useState<MarketIntelligenceEnvelope | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const generation = result?.mode === "LIVE" ? result.generation : null;
  const pin = generation ? `${generation.envelope.scan_run_id}:${generation.envelope.manifest_sha256}` : null;
  // A new P05 generation must never paint with the previous run's analytics,
  // including the frame before the effect cleanup runs.
  const data = storedData && generation && storedData.scan_run_id === generation.envelope.scan_run_id && storedData.manifest_sha256 === generation.envelope.manifest_sha256 ? storedData : null;

  useEffect(() => {
    if (!generation || !pin) return;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 5000);
    let active = true;
    setBusy(true); setData(null); setError(null); onData?.(null);
    fetchMarketIntelligence(generation, controller.signal)
      .then(value => { if (active) { setData(value); onData?.(value); } })
      .catch(cause => {
        if (cause instanceof MarketRightsError) onRightsBlocked?.();
        else if (active) { setError(cause instanceof Error ? cause.message : "Market intelligence unavailable"); onData?.(null); }
      })
      .finally(() => { clearTimeout(timeout); if (active) setBusy(false); });
    // Do not abort an older read on a generation change: a late explicit 403
    // still revokes the P05 cache and the newer visible generation.
    return () => { active = false; };
    // The immutable pin, not a render-time object identity, controls this request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pin, retry]);

  if (!generation || !pin) return <section id="market-intelligence" className="space-y-5 [overflow-wrap:anywhere]" aria-label="Market intelligence">
    <h2 className="text-xl font-semibold">Market and sector intelligence</h2>
    <p aria-live="polite" className="mt-2 text-sm text-muted">{result?.mode === "RIGHTS_BLOCKED" ? "Data rights blocked; no market metrics are displayed." : result?.mode === "PARTIAL" ? "Partial generation; breadth and sector metrics are withheld." : result?.mode === "STALE_CACHE" || result?.mode === "STATIC_SNAPSHOT" ? "Offline generation available for the leaderboard; market intelligence requires a verified live pinned response." : "Market intelligence unavailable until a complete licensed or synthetic generation is available."}</p>
    <p className="mt-2 text-sm text-muted">P13 macro and contextual intelligence: NOT_YET_CONNECTED.</p>
    <UnverifiedDetails reason={result ? "A current pinned market response is unavailable." : "Checking the generation and current rights."} sectorsOnly={sectorsOnly} />
  </section>;

  return <section id="market-intelligence" className="space-y-5 [overflow-wrap:anywhere]" aria-label="Market intelligence">
    <div className="flex flex-wrap items-start justify-between gap-3"><div><h2 className="text-xl font-semibold">Market and sector intelligence</h2><p className="mt-1 text-sm text-muted">Synthetic pinned generation · descriptive observations only · no index-wide claim</p></div><button type="button" onClick={() => setRetry(value => value + 1)} disabled={busy} className="min-h-11 rounded border border-border px-4 text-text disabled:opacity-50">Retry market intelligence</button></div>
    {busy && <p aria-live="polite" className="text-sm text-muted">Checking pinned market evidence…</p>}
    {error && <p role="alert" className="rounded border border-bear/40 p-3 text-sm text-text">{error}. No market metrics are displayed. Retry after checking the source.</p>}
    {!data && <UnverifiedDetails reason={error ? "The pinned market response failed verification." : "Checking the pinned market response."} sectorsOnly={sectorsOnly} />}
    {data && <>
      <div className="rounded border border-border bg-surface p-4 text-sm text-text-dim">
        <p>Market {data.data.market} · session {data.as_of_session_date} · run {data.scan_run_id} · method {data.method_version} · analytics {data.data.analytics_version}</p>
        <p>Coverage: {data.quality.eligible_count} eligible of {data.quality.expected_count} expected; {data.quality.expected_count - data.quality.eligible_count} not eligible. Session state: {data.data.session_status}.</p>
        <p>Regime: <strong className="text-text">{data.data.regime.label}</strong> ({data.data.regime.rule_version}; {data.data.regime.state}). This is a descriptive rule, not a forecast.</p>
        <p>Benchmark: {data.data.benchmark.state === "AVAILABLE" ? `${data.data.benchmark.label} · ${data.data.benchmark.basis} · ${data.data.benchmark.previous_session_date} → ${data.data.benchmark.session_date} · return ${data.data.benchmark.return_fraction == null ? "—" : `${(data.data.benchmark.return_fraction * 100).toFixed(2)}%`}` : `Unavailable · ${data.data.benchmark.reason ?? "no aligned rights-cleared observation"}`}. A Nifty 50 proxy is never labeled Nifty 500.</p>
        <p>Export: unavailable ({data.data.export.reason}). P13 macro/context: {data.data.macro_context.state}.</p>
        {data.data.warnings?.length > 0 && <p>Coverage notes: {data.data.warnings.join(" · ")}</p>}
      </div>
      {!sectorsOnly && <div><h3 className="mb-2 text-lg font-medium">Breadth</h3><ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{data.data.breadth.map(row => <Metric key={row.metric} row={row} />)}</ul></div>}
      {data.data.comparison ? <div className="space-y-2 rounded border border-border p-3 text-sm text-muted"><p>Comparable generation {data.data.comparison.scan_run_id} ({data.data.comparison.session_date}): {data.data.comparison.common_count} shared expected listings, {data.data.comparison.added_count} added, {data.data.comparison.removed_count} removed. Changes use paired eligible observations in that shared cohort. Classification comparable: {data.data.comparison.classification_comparable ? "yes" : "no"}; {data.data.comparison.classification_changed_count} classification or eligibility changes.</p>
        <div role="region" aria-label="Comparable breadth changes" tabIndex={0} className="overflow-x-auto"><table className="min-w-[550px] text-sm"><caption className="text-left">Percentage-point changes on matched eligible evidence; — means suppressed or unavailable.</caption><thead><tr><th scope="col" className="p-2 text-left">Metric</th><th scope="col" className="p-2 text-right">Paired observations</th><th scope="col" className="p-2 text-right">Change</th></tr></thead><tbody>{data.data.comparison.breadth.map(change => <tr key={change.metric} className="border-t border-border"><th scope="row" className="p-2 text-left font-normal">{metricNames[change.metric] ?? change.metric}</th><td className="p-2 text-right tabular-nums">{change.current.denominator}</td><td className="p-2 text-right tabular-nums">{change.change == null ? "—" : `${(change.change * 100).toFixed(1)} pp`}</td></tr>)}</tbody></table></div>
        {data.data.comparison.sector_changes.length > 0 && <details><summary className="min-h-11 cursor-pointer py-2">Sector leadership and name revisions</summary><ul>{data.data.comparison.sector_changes.map(change => <li key={change.sector_id}>{change.previous_name} → {change.name}: {change.common_count} shared; median score change {change.median_score_change == null ? "—" : fmtNum(change.median_score_change, 1)}; rank movement {change.leadership_rank_change == null ? "—" : change.leadership_rank_change}</li>)}</ul></details>}
        {data.data.comparison.classification_revisions.length > 0 && <details><summary className="min-h-11 cursor-pointer py-2">Classification name revisions</summary><ul>{data.data.comparison.classification_revisions.map(revision => <li key={revision.sector_id}>{revision.previous_name} ({revision.previous_classification_version}) → {revision.name} ({revision.classification_version}); sector ID continuity unverified, no numeric sector change inferred.</li>)}</ul></details>}
      </div> : <p className="text-sm text-muted">No verified earlier published generation is available for comparable change.</p>}
      <div id="sector-intelligence"><div className="mb-2 flex flex-wrap items-baseline justify-between gap-2"><h3 className="text-lg font-medium">Sectors</h3>{!sectorsOnly && <Link href="/sectors" className="text-sm text-accent underline">Sector detail</Link>}</div>
        <p className="mb-3 text-sm text-muted">Sector allocation: {data.data.sectors.filter(sector => sector.sector_id !== "UNKNOWN").reduce((sum, sector) => sum + sector.member_count, 0)} classified payload listings; {data.data.sectors.filter(sector => sector.sector_id === "UNKNOWN").reduce((sum, sector) => sum + sector.member_count, 0)} with unknown classification; {data.quality.expected_count - data.quality.eligible_count} excluded expected listings have no verified sector assignment. Sector rates apply only to the displayed sector members.</p>
        {data.data.sectors.length === 0 ? <p className="rounded border border-border p-4 text-sm text-muted">No classified sector observations in this generation.</p> : <div role="region" aria-label="Sector intelligence table, scroll for columns" tabIndex={0} className="overflow-x-auto rounded border border-border"><table className="w-full min-w-[1050px] text-sm"><caption className="p-3 text-left text-muted">Sector counts and descriptive metrics. Eligible count is scored listings; medians exclude missing scores. Risk and liquidity are descriptive 20-session samples. — means unavailable.</caption><thead><tr className="border-b border-border text-left"><th scope="col" className="p-3">Sector / classification</th><th scope="col" className="p-3 text-right">Members / scored</th><th scope="col" className="p-3 text-right">Median score / 100</th><th scope="col" className="p-3 text-right">Median RS rank</th><th scope="col" className="p-3 text-right">Above MA50</th><th scope="col" className="p-3 text-right">20-session volatility</th><th scope="col" className="p-3 text-right">Median turnover (INR/session)</th><th scope="col" className="p-3">Discover</th></tr></thead><tbody>{data.data.sectors.map(sector => {
          const ma = sector.breadth.find(row => row.metric === "ABOVE_MA50");
          const risk = sector.metrics.volatility_20_sessions, turnover = sector.metrics.turnover_20_sessions;
          return <tr key={`${sector.classification_version}:${sector.sector_id}`} className="border-t border-border"><th scope="row" className="p-3 font-medium"><span className="block break-words">{sector.name}</span><span className="text-xs font-normal text-muted">{sector.sector_id} · {sector.classification_version ?? "classification unverified"}</span></th><td className="p-3 text-right tabular-nums">{sector.member_count} / {sector.eligible_count}</td><td className="p-3 text-right tabular-nums">{fmtNum(sector.median_composite_score, 1)}</td><td className="p-3 text-right tabular-nums">{fmtNum(sector.median_rs_rank, 0)}</td><td className="bg-accent/10 p-3 text-right tabular-nums">{ma?.value == null ? "—" : `${(ma.value * 100).toFixed(1)}% (${ma.numerator}/${ma.denominator})`}</td><td className="p-3 text-right tabular-nums">{risk?.value == null ? "—" : `${(risk.value * 100).toFixed(2)}%`} <span className="text-xs text-muted">n={risk?.sample_size ?? 0}</span></td><td className="p-3 text-right tabular-nums">{turnover?.value == null ? "—" : turnover.value.toLocaleString("en-IN", { maximumFractionDigits: 0 })} <span className="text-xs text-muted">n={turnover?.sample_size ?? 0}</span></td><td className="p-3"><a className="inline-flex min-h-11 items-center text-accent underline" href={`/?sector_id=${encodeURIComponent(sector.sector_id)}#discover`}>View stocks</a>{process.env.NEXT_PUBLIC_TR_V2_RELATIONSHIPS === "1" && sector.sector_id !== "UNKNOWN" && <a className="block min-h-11 py-2 text-accent underline" href={`/relationships?${new URLSearchParams({ entity_id: `sector:${sector.sector_id}`, as_known_at: data.published_at, scan_run_id: data.scan_run_id, manifest_sha256: data.manifest_sha256 })}`}>Sector mechanisms</a>}</td></tr>;
        })}</tbody></table></div>}
      </div>
    </>}
  </section>;
}
