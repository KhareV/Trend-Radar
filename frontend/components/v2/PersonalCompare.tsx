"use client";

import { fmtNum, fmtPrice } from "@/lib/format";
import type { ServingItem } from "@/lib/v2/contracts";

const COLORS = ["#60a5fa", "#f59e0b", "#34d399", "#f472b6", "#a78bfa"];

/** Side-by-side comparison computed ONLY from the saved candles of the selected stocks: same dates for all, each line rebased to 100 at the start of the window. */
export default function PersonalCompare({ rows, sessions }: { rows: ServingItem[]; sessions: number }) {
  const series = rows.map(r => new Map((r.chart ?? []).filter(c => c.close != null).map(c => [c.session_date, c.close as number])));
  const common = [...(series[0]?.keys() ?? [])].filter(d => series.every(s => s.has(d))).sort().slice(-sessions);
  const lines = rows.map((_, i) => common.map(d => (series[i].get(d) as number) / (series[i].get(common[0]) as number) * 100));
  const all = lines.flat(), lo = Math.min(...all), hi = Math.max(...all);
  const W = 900, H = 300, x = (i: number) => 40 + (i / Math.max(1, common.length - 1)) * (W - 50), y = (v: number) => 10 + (1 - (v - lo) / Math.max(1e-9, hi - lo)) * (H - 30);
  const ret = (i: number) => (lines[i].length ? lines[i][lines[i].length - 1] - 100 : null);
  const yn = (v: boolean | null | undefined) => (v == null ? "—" : v ? "Yes" : "No");
  return <section aria-label="Comparison of your saved stocks" className="space-y-4">
    <div role="region" aria-label="Comparison table, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border"><table className="w-full min-w-[640px] text-left text-sm"><caption className="sr-only">Metrics from your saved scan</caption>
      <thead><tr className="border-b border-border"><th scope="col" className="p-3">Stock</th>{rows.map((r, i) => <th key={r.listing_id} scope="col" className="p-3 text-right"><span style={{ color: COLORS[i] }}>●</span> {r.ticker}</th>)}</tr></thead>
      <tbody>{([
        ["Name", (r: ServingItem) => r.name ?? "—"], ["Sector", (r: ServingItem) => r.sector ?? "—"], ["Last price", (r: ServingItem) => fmtPrice(r.last_price ?? null)],
        ["Composite / 100", (r: ServingItem) => fmtNum(r.composite_score ?? null, 1)], ["RS rank", (r: ServingItem) => fmtNum(r.rs_rank ?? null, 0)],
        ["Trend template", (r: ServingItem) => yn(r.trend_template_pass)], ["VCP setup", (r: ServingItem) => yn(r.vcp_detected)],
      ] as [string, (r: ServingItem) => string][]).map(([label, get]) => <tr key={label} className="border-b border-border"><th scope="row" className="p-3 font-normal text-muted">{label}</th>{rows.map(r => <td key={r.listing_id} className="p-3 text-right tabular-nums">{get(r)}</td>)}</tr>)}
        <tr><th scope="row" className="p-3 font-normal text-muted">Change over {common.length} common sessions</th>{rows.map((r, i) => <td key={r.listing_id} className="p-3 text-right tabular-nums">{ret(i) == null ? "—" : `${(ret(i) as number) >= 0 ? "+" : ""}${(ret(i) as number).toFixed(1)}%`}</td>)}</tr></tbody></table></div>
    {common.length > 1 ? <div className="rounded border border-border bg-surface p-3"><p className="mb-2 text-sm text-muted">Price performance, rebased to 100 on {common[0]} ({common[0]} to {common[common.length - 1]})</p>
      <svg role="img" aria-label={`Rebased price performance of ${rows.map(r => r.ticker).join(", ")}`} viewBox={`0 0 ${W} ${H}`} className="w-full">
        {[lo, (lo + hi) / 2, hi].map(v => <g key={v}><line x1="40" x2={W - 10} y1={y(v)} y2={y(v)} stroke="currentColor" strokeOpacity="0.15" /><text x="4" y={y(v) + 4} fontSize="11" fill="currentColor" opacity="0.7">{v.toFixed(0)}</text></g>)}
        {lines.map((l, i) => <polyline key={rows[i].listing_id} fill="none" stroke={COLORS[i]} strokeWidth="2" points={l.map((v, k) => `${x(k)},${y(v)}`).join(" ")} />)}
      </svg></div> : <p className="text-sm text-muted">These stocks share fewer than two saved trading days, so no chart can be drawn.</p>}
    <p className="text-xs text-muted">Computed from your saved scan only (not live prices). Nothing is estimated or filled in.</p>
  </section>;
}
