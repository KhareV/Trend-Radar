"use client";

import Link from "next/link";
import type { ApiEnvelope, ServingItem } from "@/lib/v2/contracts";
import { qualityNotices, type EvidenceEnvelope, type EvidenceMode, type RiskMetric } from "@/lib/v2/evidence";
import { fmtNum, fmtPct } from "@/lib/format";
import { STAND_IN_NOTE, legacyStateText, own, unitLabel, why } from "@/lib/v2/reasons";
import LineChart from "./LineChart";

const LABELS: Record<string, string> = {
  volatility_63: "Realized volatility, 63 returns", volatility_252: "Realized volatility, 252 returns",
  max_drawdown_252: "Maximum drawdown, 252 sessions", current_drawdown_252: "Current drawdown, 252 sessions", drawdown_recovery_252: "Recovery after maximum drawdown",
  beta_252: "Beta vs pinned benchmark, 252 returns", correlation_252: "Correlation vs pinned benchmark, 252 returns",
  gap_frequency_126: "Opening-gap frequency (|gap| ≥ 2%), 126 sessions", largest_up_gap_126: "Largest up gap, 126 sessions", largest_down_gap_126: "Largest down gap, 126 sessions",
  average_volume_20: "Average volume, 20 sessions", zero_volume_sessions_20: "Zero-volume sessions, 20 sessions", estimated_turnover_20: "Estimated turnover, 20 sessions",
  ma50_distance: "Distance from 50-session average", ma200_distance: "Distance from 200-session average",
};
const inr = (v: number) => v.toLocaleString("en-IN", { maximumFractionDigits: 0 });

export function metricText(metric: RiskMetric): string {
  if (metric.status !== "AVAILABLE" || metric.value === null) return "N/A";
  if (metric.unit.startsWith("fraction")) return fmtPct(metric.value, 2, metric.name.includes("drawdown") || metric.name.includes("gap") || metric.name.includes("distance"));
  if (metric.unit === "ratio") return fmtNum(metric.value, 2);
  if (metric.unit === "sessions") return `${metric.value.toFixed(0)}`;
  return inr(metric.value);
}
// Invalidation wording describes whether a stated rule condition holds; it is not a trade signal.
const STATUS_TEXT: Record<string, string> = { MET: "Met", NOT_MET: "Not met", UNKNOWN: "Unknown", TRIGGERED: "Condition holds", NOT_TRIGGERED: "Condition does not hold" };

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return <section aria-labelledby={`${id}-h`} className="space-y-3 rounded-xl border border-border bg-surface p-4"><h2 id={`${id}-h`} className="text-base font-semibold">{title}</h2>{children}</section>;
}
const wrap = (label: string, children: React.ReactNode) => <div role="region" aria-label={label} tabIndex={0} className="overflow-x-auto">{children}</div>;
const cell = "p-2 text-right tabular-nums align-top";

export default function EvidenceView({ row, envelope, mode, reason, generation, onRetry, busy }: {
  row: ServingItem; envelope: EvidenceEnvelope | null; mode: EvidenceMode; reason: string | null;
  generation: ApiEnvelope<unknown>; onRetry: () => void; busy: boolean;
}) {
  const evidence = envelope?.data ?? null;
  const links = <ul className="flex flex-wrap gap-3 text-sm" aria-label="Related views">
    <li><Link className="inline-flex min-h-11 items-center text-accent underline" href={`/compare?ids=${encodeURIComponent(row.listing_id)}`}>Compare with other listings</Link></li>
    <li><Link className="inline-flex min-h-11 items-center text-accent underline" href="/#advanced-screener">Open the advanced screener</Link></li>
    {row.sector ? <li><Link className="inline-flex min-h-11 items-center text-accent underline" href={`/?sector=${encodeURIComponent(row.sector)}`}>List this raw sector label in the leaderboard</Link></li> : null}
    <li><span className="inline-flex min-h-11 items-center text-muted">Watchlist and alerts are not connected yet (NOT_CONNECTED, planned for P14)</span></li>
  </ul>;
  const head = <header className="space-y-1">
    <h1 className="break-words text-xl font-semibold">{row.ticker} <span className="text-base font-normal text-muted">{row.name ?? ""}</span></h1>
    <p className="break-all text-sm text-muted">Listing {row.listing_id} · raw sector label {row.sector ?? "unknown"} (unverified) · session {generation.as_of_session_date}</p>
  </header>;
  const banner = <div className="break-words rounded border border-border bg-surface-2 p-3 text-sm">
    <p className="font-semibold">{mode === "LIVE" ? "Live API · synthetic fixture" : mode === "STALE_CACHE" ? "Offline · verified cached evidence (not current)" : mode === "RIGHTS_BLOCKED" ? "Data rights blocked" : "Evidence unavailable"}</p>
    <p>Generation {generation.scan_run_id} · method {generation.method_version} · published {generation.published_at} (UTC) · {generation.quality.accounted_count}/{generation.quality.expected_count} accounted · {generation.quality.eligible_count} eligible</p>
    {reason && mode !== "LIVE" ? <p className="mt-1">Live source unavailable: {reason}</p> : null}
    <button type="button" aria-disabled={busy} onClick={() => { if (!busy) onRetry(); }} className="mt-2 min-h-11 rounded border border-control px-4 py-2">{busy ? "Checking…" : "Retry live evidence"}</button>
  </div>;
  if (!evidence) {
    return <div className="space-y-4">{head}{banner}
      <Section id="restricted" title="Stock summary only">
        <p>The pinned generation lists this stock with a legacy_v1 composite of {fmtNum(row.composite_score ?? null, 1)} / 100 (unverified without its factor evidence) and a last price of {row.last_price == null ? "—" : `₹${fmtNum(row.last_price, 2)}`}, both as of session {generation.as_of_session_date}. {mode === "RIGHTS_BLOCKED" ? "Evidence is withheld because data rights are blocked." : "Factor, risk and transition evidence is not available from this source right now; it is never estimated from the summary."}</p>
      </Section>{links}</div>;
  }
  const legacy = evidence.legacy_score, candidate = evidence.candidate_score;
  const notices = qualityNotices(evidence);
  const bars = evidence.price_series.bars;
  const basis = evidence.price_series.price_basis;
  return <div className="space-y-5">{head}{banner}
    <div role="group" aria-label="Data quality notices" className="space-y-3 empty:hidden">
      {notices.map(notice => <p key={notice.id} className={notice.severity === "error" ? "rounded border border-bear/60 p-3 text-sm text-bear" : "rounded border border-warn/60 p-3 text-sm text-warn"}>{notice.text}</p>)}
    </div>

    <Section id="score" title="Score decomposition">
      <p className="text-sm text-muted">Frozen <strong>legacy_v1</strong> composite: each factor contributes weight × sub-score, in points out of 100. Factors that were missing, insufficient, stale or in error are marked as a <strong>default stand-in</strong> — the frozen method substituted a fixed default value there ({STAND_IN_NOTE}), so it is not observed evidence. The shadow method (<strong>candidate_coverage_v1</strong>, disabled, never published) is shown separately and never changes the legacy score.</p>
      <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
        <div><dt className="inline text-muted">Published composite (legacy_v1): </dt><dd className="inline font-semibold">{fmtNum(legacy.published_composite, 2)} / 100</dd></div>
        <div><dt className="inline text-muted">Recomputed from factor rows: </dt><dd className="inline font-semibold">{legacy.status !== "UNAVAILABLE" ? `${fmtNum(legacy.recomputed_total, 2)} / 100` : `N/A (${why(legacy.reason)})`}</dd></div>
        <div><dt className="inline text-muted">Weight on default stand-ins: </dt><dd className="inline">{fmtPct(legacy.neutral_fallback_weight, 1, false)}</dd></div>
        <div><dt className="inline text-muted">Shadow method (disabled): </dt><dd className="inline">{candidate.status === "SHADOW_DISABLED" ? `${fmtNum(candidate.total_score, 2)} / 100 on ${fmtPct(candidate.eligible_weight, 1, false)} of factor weight${candidate.eligible ? "" : " (below its eligibility threshold)"}` : `N/A (${why(candidate.reason)})`}</dd></div>
      </dl>
      {wrap("Factor decomposition, scroll for columns", <table className="w-full min-w-[920px] text-sm">
        <caption className="sr-only">Ten factors: legacy weight, sub-score, contribution, state and counting status, then the shadow method score, effective weight, contribution and state. Points are out of 100.</caption>
        <thead><tr className="border-b border-border text-left"><th scope="col" className="p-2">Factor</th><th scope="col" className={cell}>Weight</th><th scope="col" className={cell}>Legacy sub-score (pts)</th><th scope="col" className={cell}>Contribution (pts)</th><th scope="col" className="p-2">Legacy state</th><th scope="col" className={cell}>Raw observation</th><th scope="col" className={cell}>Shadow score (pts)</th><th scope="col" className={cell}>Shadow weight</th><th scope="col" className={cell}>Shadow contribution (pts)</th><th scope="col" className="p-2">Shadow state</th></tr></thead>
        <tbody>{evidence.factors.map(line => <tr key={line.factor_id} className="border-b border-border">
          <th scope="row" className="p-2 text-left font-normal">{line.label}</th>
          <td className={cell}>{fmtPct(line.legacy_weight, 0, false)}</td>
          <td className={cell}>{line.legacy.score !== null ? fmtNum(line.legacy.score, 1) : line.legacy.stand_in_score !== null ? `${fmtNum(line.legacy.stand_in_score, 1)} (stand-in)` : "—"}</td>
          <td className={cell}>{line.legacy.contribution === null ? "—" : `${fmtNum(line.legacy.contribution, 4)}${line.legacy.counted_as === "NEUTRAL_FALLBACK" ? " (stand-in)" : ""}`}</td>
          <td className="p-2">{legacyStateText(line.legacy.state, line.legacy.counted_as)}</td>
          <td className={cell}>{line.legacy.raw_value === null ? "—" : `${fmtNum(line.legacy.raw_value, 4)} ${line.legacy.raw_unit ?? ""}`}</td>
          <td className={cell}>{line.candidate.score === null ? "—" : fmtNum(line.candidate.score, 1)}</td>
          <td className={cell}>{line.candidate.effective_weight === null ? "—" : fmtPct(line.candidate.effective_weight, 1, false)}</td>
          <td className={cell}>{line.candidate.contribution === null ? "—" : fmtNum(line.candidate.contribution, 4)}</td>
          <td className="p-2">{line.candidate.state === "ABSENT" ? "Not exported" : line.candidate.state === "VALID" ? "Valid" : `${line.candidate.state.toLowerCase().replaceAll("_", " ")}${line.candidate.reason ? ` — ${line.candidate.reason}` : ""}`}</td>
        </tr>)}</tbody>
        <tfoot><tr className="font-semibold"><th scope="row" className="p-2 text-left">Total</th><td className={cell}>100%</td><td className={cell} /><td className={cell}>{legacy.contribution_sum === null ? "—" : fmtNum(legacy.contribution_sum, 4)}</td><td className="p-2" colSpan={2}>{legacy.status !== "UNAVAILABLE" ? `rounding residual ${fmtNum(legacy.residual, 4)}` : ""}</td><td className={cell} /><td className={cell}>{candidate.eligible_weight === null ? "—" : fmtPct(candidate.eligible_weight, 1, false)}</td><td className={cell}>{candidate.status === "SHADOW_DISABLED" ? fmtNum(candidate.total_score, 2) : "—"}</td><td className="p-2">{candidate.status === "SHADOW_DISABLED" ? `residual ${fmtNum(candidate.rounding_residual, 4)}` : ""}</td></tr></tfoot>
      </table>)}
      <details><summary className="min-h-11 cursor-pointer py-3 text-sm text-accent">Calculation trace for the shadow method</summary>
        {candidate.status === "SHADOW_DISABLED" ? <div className="space-y-2 text-sm"><p className="break-all">Policy {candidate.policy_id} · as known at {candidate.as_known_at} · cohort {candidate.cohort_digest} · evidence digest {candidate.evidence_digest}</p>
          {wrap("Shadow factor provenance", <table className="w-full min-w-[640px] text-sm"><caption className="sr-only">Lookback, price basis, vintage and availability time per shadow factor</caption><thead><tr><th scope="col" className="p-2 text-left">Factor</th><th scope="col" className={cell}>Lookback (sessions)</th><th scope="col" className="p-2">Price basis</th><th scope="col" className="p-2">Source vintage</th><th scope="col" className="p-2">Available at (UTC)</th><th scope="col" className="p-2">Input digest</th></tr></thead>
            <tbody>{evidence.factors.filter(line => line.candidate.state === "VALID").map(line => <tr key={line.factor_id} className="border-t border-border"><th scope="row" className="p-2 text-left font-normal">{line.label}</th><td className={cell}>{line.candidate.lookback_sessions}</td><td className="p-2">{line.candidate.price_basis}</td><td className="p-2">{line.candidate.source_vintage}</td><td className="p-2">{line.candidate.available_at}</td><td className="break-all p-2">{line.candidate.input_digest?.slice(0, 16)}…</td></tr>)}</tbody></table>)}</div> : <p className="text-sm">Not available: {why(candidate.reason)}.</p>}
      </details>
    </Section>

    <Section id="chart" title="Price chart">
      {bars.length ? <LineChart title={`${row.ticker} close, last ${bars.length} sessions`} description={`${evidence.price_series.state === "STALE" ? "STALE — " : ""}Price basis: ${basis ?? "undeclared"}${evidence.price_series.adjustment_vintage ? ` (${evidence.price_series.adjustment_vintage})` : ""}. Calendar ${evidence.price_series.calendar_version ?? "unverified"}. Prices are INR per share.`}
        dates={bars.map(bar => bar.session_date)} series={[{ id: "close", label: `${row.ticker} close (INR/share)`, values: bars.map(bar => bar.close) }]} unit="INR/share"
        caption="This chart comes from the same pinned generation and response as every number on this page. It is descriptive and implies nothing about future prices." /> : <p>No chart bars are available in this generation.</p>}
    </Section>

    <Section id="risk" title="Risk and liquidity profile">
      <p className="text-sm text-muted">Descriptive and backward-looking ({evidence.risk.method_version}). Benchmark: {evidence.risk.benchmark.label}{evidence.risk.benchmark.basis === "INDEX_PROXY" ? " (a proxy, not the exact index)" : ""}. Status: {evidence.risk.status.toLowerCase()}. There is no &ldquo;safe&rdquo; rating and nothing here sizes a position.</p>
      {wrap("Risk metrics, scroll for columns", <table className="w-full min-w-[640px] text-sm">
        <caption className="sr-only">Each metric with value, unit, window, number of observations and, when unavailable, the reason</caption>
        <thead><tr className="border-b border-border text-left"><th scope="col" className="p-2">Metric</th><th scope="col" className={cell}>Value</th><th scope="col" className="p-2">Unit</th><th scope="col" className="p-2">Window</th><th scope="col" className={cell}>Observations</th><th scope="col" className="p-2">Status</th></tr></thead>
        <tbody>{evidence.risk.metrics.map(metric => <tr key={metric.name} className="border-b border-border"><th scope="row" className="p-2 text-left font-normal">{own(LABELS, metric.name) ?? metric.name}</th><td className={cell}>{metricText(metric)}</td><td className="p-2">{unitLabel(metric.unit)}</td><td className="p-2">{metric.window}</td><td className={cell}>{metric.observations}</td><td className="p-2">{metric.status === "AVAILABLE" ? "Available" : `Unavailable — ${why(metric.reason)}`}</td></tr>)}</tbody>
      </table>)}
      <ul className="list-disc space-y-1 pl-5 text-sm text-muted">{evidence.risk.caveats.map(caveat => <li key={caveat}>{caveat}</li>)}</ul>
      {evidence.risk.sector_exposure.state === "AVAILABLE" ? <p className="text-sm">Pinned classification {String(evidence.risk.sector_exposure.sector_name)}: {String(evidence.risk.sector_exposure.sector_listing_count)} of {String(evidence.risk.sector_exposure.eligible_listing_count)} eligible listings ({fmtPct(Number(evidence.risk.sector_exposure.listing_count_share), 1, false)} by listing count; not a portfolio or market-cap weight).</p> : <p className="text-sm text-muted">Sector exposure unavailable: {why(String(evidence.risk.sector_exposure.reason ?? ""))}</p>}
    </Section>

    <Section id="setup" title="Setup rules and invalidation conditions">
      <p className="text-sm text-muted">{evidence.setup.disclaimer}</p>
      <div className="grid gap-4 md:grid-cols-2">
        <div><h3 className="font-semibold">Setup criteria</h3><ul className="mt-2 space-y-2 text-sm">{evidence.setup.criteria.map(item => <li key={item.criterion_id}><span className="font-semibold">{(own(STATUS_TEXT, item.status) ?? item.status)}</span> — {item.label}<span className="block text-muted">{item.evidence}</span></li>)}</ul></div>
        <div><h3 className="font-semibold">Invalidation conditions</h3><ul className="mt-2 space-y-2 text-sm">{evidence.setup.invalidations.map(item => <li key={item.condition_id}><span className="font-semibold">{(own(STATUS_TEXT, item.status) ?? item.status)}</span> — {item.label}<span className="block text-muted">{item.evidence}</span></li>)}</ul></div>
      </div>
    </Section>

    <Section id="transitions" title="What changed since the earlier generation?">
      {evidence.transitions.state === "UNAVAILABLE" ? <p>No comparison available: {why(evidence.transitions.reason)}.</p> : <div className="space-y-3 text-sm">
        <p className="break-all">Baseline generation {evidence.transitions.baseline?.scan_run_id} · session {evidence.transitions.baseline?.session_date} · method {evidence.transitions.baseline?.method_version}. Price movement, factor change and membership change are shown separately.</p>
        <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-2">
          <div><dt className="inline text-muted">Membership: </dt><dd className="inline">{String(evidence.transitions.cohort.added)} listings added, {String(evidence.transitions.cohort.removed)} removed; eligible {String(evidence.transitions.cohort.baseline_eligible)} → {String(evidence.transitions.cohort.current_eligible)}</dd></div>
          <div><dt className="inline text-muted">Composite rank: </dt><dd className="inline">{evidence.transitions.rank_change.status === "AVAILABLE" ? `${String(evidence.transitions.rank_change.rank_before)} of ${String(evidence.transitions.rank_change.cohort_size_before)} → ${String(evidence.transitions.rank_change.rank_now)} of ${String(evidence.transitions.rank_change.cohort_size_now)} (top share ${fmtPct(Number(evidence.transitions.rank_change.top_share_before), 0, false)} → ${fmtPct(Number(evidence.transitions.rank_change.top_share_now), 0, false)})` : `N/A (${why(String(evidence.transitions.rank_change.reason ?? ""))})`}</dd></div>
          <div><dt className="inline text-muted">Composite score: </dt><dd className="inline">{evidence.transitions.score_change.status === "AVAILABLE" ? `${fmtNum(Number(evidence.transitions.score_change.before), 2)} → ${fmtNum(Number(evidence.transitions.score_change.now), 2)} (${fmtNum(Number(evidence.transitions.score_change.change), 2)} pts)` : `N/A (${why(String(evidence.transitions.score_change.reason ?? ""))})`}</dd></div>
          <div><dt className="inline text-muted">Close (each from its own generation): </dt><dd className="inline">{evidence.transitions.price_movement.status === "AVAILABLE" ? fmtPct(Number(evidence.transitions.price_movement.change_fraction), 2) : `N/A (${why(String(evidence.transitions.price_movement.reason ?? ""))})`}</dd></div>
        </dl>
        {evidence.transitions.factor_comparison.status === "UNAVAILABLE" ? <p>Factor changes are not compared: {why(evidence.transitions.factor_comparison.reason)}.</p>
          : evidence.transitions.factor_changes.length ? wrap("Factor changes", <table className="w-full min-w-[520px]"><caption className="sr-only">Legacy sub-scores that changed</caption><thead><tr><th scope="col" className="p-2 text-left">Factor</th><th scope="col" className={cell}>Before (pts)</th><th scope="col" className={cell}>After (pts)</th><th scope="col" className={cell}>Change (pts)</th></tr></thead><tbody>{evidence.transitions.factor_changes.map(item => <tr key={item.factor_id} className="border-t border-border"><th scope="row" className="p-2 text-left font-normal">{item.factor_id}</th><td className={cell}>{fmtNum(item.before_score, 1)} ({item.before_state})</td><td className={cell}>{fmtNum(item.after_score, 1)} ({item.after_state})</td><td className={cell}>{fmtNum(item.change, 1)}</td></tr>)}</tbody></table>) : <p>No legacy factor sub-score changed.</p>}
        {evidence.transitions.rule_comparison.status === "UNAVAILABLE" ? <p>Setup rule changes are not compared: {why(evidence.transitions.rule_comparison.reason)}.</p>
          : evidence.transitions.rule_comparison.status === "PARTIAL" ? <div><p>Compared {evidence.transitions.rule_comparison.compared_ids?.length} rules; {why(evidence.transitions.rule_comparison.reason)}. Not evaluated: {evidence.transitions.rule_comparison.skipped_ids?.map(id => id.replaceAll("_", " ")).join(", ")}.</p>
            {evidence.transitions.rule_transitions.length ? <ul className="list-disc pl-5">{evidence.transitions.rule_transitions.map(item => <li key={item.criterion_id}>{item.criterion_id.replaceAll("_", " ")}: {own(STATUS_TEXT, item.before) ?? item.before} → {own(STATUS_TEXT, item.after) ?? item.after}</li>)}</ul> : <p>No change among the rules that were compared.</p>}</div>
          : evidence.transitions.rule_transitions.length ? <ul className="list-disc pl-5">{evidence.transitions.rule_transitions.map(item => <li key={item.criterion_id}>{item.criterion_id.replaceAll("_", " ")}: {own(STATUS_TEXT, item.before) ?? item.before} → {own(STATUS_TEXT, item.after) ?? item.after}</li>)}</ul> : <p>No declared setup rule changed state.</p>}
        <ul className="list-disc pl-5 text-muted">{evidence.transitions.notes.map(note => <li key={note}>{note}</li>)}</ul>
      </div>}
    </Section>

    <Section id="context" title="Financial and event context">
      <ul className="space-y-1 text-sm">{evidence.context_tabs.map(tab => <li key={tab.tab_id} className="text-muted">{tab.label} — not connected ({tab.state}), planned for {tab.available_after}</li>)}</ul>
      <p className="text-sm text-muted">No statement, event or AI summary is displayed or inferred for this stock.</p>
    </Section>

    <details className="rounded-xl border border-border bg-surface p-4"><summary className="min-h-11 cursor-pointer py-2">Sources and integrity</summary>
      <ul className="mt-2 space-y-1 break-all text-sm">{evidence.source_refs.map(ref => <li key={ref.ref}>{ref.kind}: {ref.ref}{ref.sha256 ? ` · SHA256 ${ref.sha256}` : ""}</li>)}</ul>
      <p className="mt-2 text-sm text-muted">Identity: {evidence.identity.identity_state === "FIXTURE_LINK" ? `issuer ${evidence.identity.issuer_id}, instrument ${evidence.identity.instrument_id} (fixture link, not a verified registry entry)` : "issuer and instrument unresolved"}. {evidence.warnings.join(" · ").replaceAll("_", " ").toLowerCase()}.</p>
    </details>
    {links}
  </div>;
}
