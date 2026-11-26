"use client";

import Link from "next/link";
import { fmtNum } from "@/lib/format";
import type { ServingItem } from "@/lib/v2/contracts";

const median = (v: number[]) => { if (!v.length) return null; const s = [...v].sort((a, b) => a - b), m = Math.floor(s.length / 2); return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

/** Sector table computed from the sector recorded for each stock in YOUR saved scan. Missing values are left out of averages, never filled in. */
export default function PersonalSectors({ rows }: { rows: ServingItem[] }) {
  const groups = new Map<string, ServingItem[]>();
  for (const r of rows) { const k = r.sector ?? "Unknown"; groups.set(k, [...(groups.get(k) ?? []), r]); }
  const list = [...groups.entries()].map(([sector, items]) => {
    const scores = items.map(i => i.composite_score).filter((v): v is number => v != null);
    const top = items.filter(i => i.composite_score != null).sort((a, b) => (b.composite_score as number) - (a.composite_score as number))[0];
    return { sector, n: items.length, avg: scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : null, rs: median(items.map(i => i.rs_rank).filter((v): v is number => v != null)),
      tt: items.filter(i => i.trend_template_pass).length, vcp: items.filter(i => i.vcp_detected).length, top };
  }).sort((a, b) => (b.avg ?? -1) - (a.avg ?? -1));
  return <section aria-label="Sectors in your saved scan" className="space-y-3">
    <p className="text-sm text-muted">Grouped by the sector recorded in your saved scan, highest average score first. Click a sector to see its stocks.</p>
    <div role="region" aria-label="Sector table, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border"><table className="w-full min-w-[720px] text-left text-sm">
      <caption className="sr-only">Sector summary from your saved scan</caption>
      <thead><tr className="border-b border-border"><th scope="col" className="p-3">Sector</th><th scope="col" className="p-3 text-right">Stocks</th><th scope="col" className="p-3 text-right">Avg score</th><th scope="col" className="p-3 text-right">Median RS</th>
        <th scope="col" className="p-3 text-right">Trend template</th><th scope="col" className="p-3 text-right">VCP</th><th scope="col" className="p-3">Top stock</th></tr></thead>
      <tbody>{list.map(s => <tr key={s.sector} className="border-b border-border">
        <th scope="row" className="p-3 font-normal"><Link className="inline-flex min-h-11 items-center text-accent underline" href={`/?sector=${encodeURIComponent(s.sector)}`}>{s.sector}</Link></th>
        <td className="p-3 text-right tabular-nums">{s.n}</td><td className="p-3 text-right tabular-nums">{fmtNum(s.avg, 1)}</td><td className="p-3 text-right tabular-nums">{fmtNum(s.rs, 0)}</td>
        <td className="p-3 text-right tabular-nums">{s.tt}</td><td className="p-3 text-right tabular-nums">{s.vcp}</td>
        <td className="p-3">{s.top ? <Link className="text-accent underline" href={`/stock/${encodeURIComponent(s.top.listing_id)}`}>{s.top.ticker}</Link> : "—"}{s.top ? <span className="ml-1 text-xs text-muted">({fmtNum(s.top.composite_score ?? null, 1)})</span> : null}</td></tr>)}</tbody></table></div>
  </section>;
}
