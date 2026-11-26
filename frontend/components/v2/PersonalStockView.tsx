"use client";

import StockChart from "@/components/StockChart";
import { fmtNum, fmtPrice } from "@/lib/format";
import type { ServingItem } from "@/lib/v2/contracts";
import type { ChartData } from "@/lib/types";

type Point = { time: string; value: number | null };

function sma(closes: number[], times: string[], n: number): Point[] {
  return closes.map((_, i) => ({ time: times[i], value: i + 1 < n ? null : closes.slice(i + 1 - n, i + 1).reduce((a, b) => a + b, 0) / n }));
}

/** Chart inputs derived ONLY from the saved candles: moving averages and Bollinger bands are plain arithmetic on those closes. Nothing is fetched or filled in. */
export function chartFromItem(item: ServingItem): ChartData | null {
  const bars = (item.chart ?? []).filter(c => c.open != null && c.high != null && c.low != null && c.close != null);
  if (!bars.length) return null;
  const times = bars.map(c => c.session_date), closes = bars.map(c => c.close as number);
  const mid = sma(closes, times, 20);
  const band = closes.map((_, i) => {
    if (i + 1 < 20) return 0;
    const w = closes.slice(i + 1 - 20, i + 1), m = mid[i].value as number;
    return Math.sqrt(w.reduce((a, b) => a + (b - m) ** 2, 0) / 20);
  });
  return {
    candles: bars.map(c => ({ time: c.session_date, open: c.open as number, high: c.high as number, low: c.low as number, close: c.close as number, volume: c.volume ?? 0 })),
    ma50: sma(closes, times, 50), ma150: sma(closes, times, 150), ma200: sma(closes, times, 200),
    bb_mid: mid, bb_upper: mid.map((p, i) => ({ time: p.time, value: p.value == null ? null : p.value + 2 * band[i] })), bb_lower: mid.map((p, i) => ({ time: p.time, value: p.value == null ? null : p.value - 2 * band[i] })),
  } as ChartData;
}

const yesNo = (v: boolean | null | undefined) => (v == null ? "—" : v ? "Yes" : "No");

export default function PersonalStockView({ row }: { row: ServingItem }) {
  const chart = chartFromItem(row);
  const facts: [string, string][] = [["Last price", fmtPrice(row.last_price ?? null)], ["Composite score", `${fmtNum(row.composite_score ?? null, 1)} / 100`], ["RS rank", `${fmtNum(row.rs_rank ?? null, 0)} / 99`],
    ["Trend template", yesNo(row.trend_template_pass)], ["VCP setup", yesNo(row.vcp_detected)]];
  return <section aria-label={`${row.ticker} details`} className="space-y-5">
    <div className="rounded-xl border border-border bg-surface p-5">
      <h1 className="text-2xl font-semibold">{row.ticker} <span className="text-base font-normal text-muted">{row.name ?? ""}</span></h1>
      <p className="mt-1 text-sm text-muted">{row.sector ?? "Sector not recorded"} · {row.listing_id}</p>
      <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">{facts.map(([k, v]) => <div key={k}><dt className="text-xs uppercase tracking-wide text-muted">{k}</dt><dd className="mt-0.5 text-lg font-semibold tabular-nums">{v}</dd></div>)}</dl>
    </div>
    <p className="rounded border border-border bg-surface p-3 text-sm text-muted">Your saved scan, not live prices. Company evidence, fundamentals and context are not available for this data (they need rights-cleared sources).</p>
    {chart ? <div className="rounded-xl border border-border bg-surface p-4"><StockChart chartData={chart} ticker={row.ticker} /></div> : <p className="text-sm text-muted">No price history was saved for this stock.</p>}
  </section>;
}
