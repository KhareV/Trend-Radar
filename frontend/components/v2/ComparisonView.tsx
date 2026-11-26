"use client";

import { fmtNum, fmtPct } from "@/lib/format";
import { comparisonNotices, uncodedNotes, type CellValue, type ComparisonEnvelope } from "@/lib/v2/evidence";
import { own, unitLabel, why } from "@/lib/v2/reasons";
import LineChart from "./LineChart";

const inr = (v: number) => v.toLocaleString("en-IN", { maximumFractionDigits: 0 });
const SIGNED = /return|drawdown|gap|distance/;
export function cellText(metricId: string, unit: string, cell: CellValue): string {
  if (cell.status !== "AVAILABLE" || cell.value === null) return "N/A";
  if (unit.startsWith("fraction")) return fmtPct(cell.value, 2, SIGNED.test(metricId));
  if (unit === "ratio") return fmtNum(cell.value, 2);
  if (unit === "points / 100") return fmtNum(cell.value, 1);
  if (unit === "percentile points") return fmtNum(cell.value, 0);
  if (unit === "INR/share") return `₹${fmtNum(cell.value, 2)}`;
  return inr(cell.value);
}

export default function ComparisonView({ envelope }: { envelope: ComparisonEnvelope }) {
  const data = envelope.data, period = data.aligned_period, notices = comparisonNotices(data);
  const name = (id: string) => data.listings.find(item => item.listing_id === id)?.ticker ?? id;
  const unavailable = data.rows.flatMap(row => Object.entries(row.values).filter(([, cell]) => cell.status !== "AVAILABLE").map(([id, cell]) => ({ key: `${row.metric_id}|${id}`, text: `${row.label} · ${name(id)}: ${why(cell.reason)}` })));
  return <div className="space-y-4">
    <div className="break-words rounded border border-border bg-surface-2 p-3 text-sm">
      <p className="font-semibold">{period.state === "AVAILABLE" ? `Aligned period ${period.start} to ${period.end} · ${period.sessions} common sessions of ${period.sessions_requested} requested` : `No aligned period: ${why(period.reason)}`}</p>
      <p>Generation {envelope.scan_run_id} · method {envelope.method_version} · price basis {period.price_basis ?? "undeclared"} · calendar {period.calendar_version ?? "unverified"} · every value on this page comes from this one generation.</p>
    </div>
    <div role="group" aria-label="Data quality notices" className="space-y-3 empty:hidden">
      {notices.map(notice => <p key={notice.id} className="rounded border border-warn/60 p-3 text-sm text-warn">{notice.text}</p>)}
    </div>
    {period.state === "AVAILABLE" ? <LineChart title="Indexed close, first common session = 100" description={`Each line is rebased to 100 on ${period.start}. Only sessions where every compared listing has a valid close are used.`}
      dates={data.series.dates} unit="index points"
      series={[...data.listings.filter(item => own(data.series.values, item.listing_id)).map(item => ({ id: item.listing_id, label: item.ticker, values: own(data.series.values, item.listing_id) ?? [] })), ...(data.series.benchmark_values ? [{ id: "benchmark", label: `Benchmark ${data.series.benchmark_id}`, values: data.series.benchmark_values }] : [])]}
      caption="Index points are not INR. The chart is descriptive and implies nothing about future performance." /> : null}
    <p className="text-xs text-muted">On narrow screens scroll the table sideways; the metric names stay in view.</p>
    <div role="region" aria-label="Comparison table, scroll for all listings" tabIndex={0} className="overflow-x-auto rounded-xl border border-border bg-surface">
      <table className="w-full min-w-[560px] text-sm">
        <caption className="p-3 text-left text-muted">Descriptive values for the same window and method. N/A means the value is withheld with a reason listed below. Nothing is highlighted as better or worse, and none of this is a recommendation.</caption>
        <thead><tr className="border-b border-border"><th scope="col" className="sticky left-0 z-10 max-w-[9rem] break-words bg-surface p-3 text-left sm:max-w-none">Metric</th><th scope="col" className="p-3 text-left">Unit</th>{data.listings.map(item => <th key={item.listing_id} scope="col" className="p-3 text-right font-mono">{item.ticker}<span className="block text-xs font-normal text-muted">{item.sector_name ?? "sector unverified"}</span></th>)}</tr></thead>
        <tbody>{data.rows.map(row => <tr key={row.metric_id} className="border-b border-border">
          <th scope="row" className="sticky left-0 z-10 max-w-[9rem] break-words bg-surface p-3 text-left font-normal sm:max-w-none">{row.label}{!row.comparable ? <span className="block text-xs text-warn">Not comparable across listings: {row.reason?.toLowerCase().replaceAll("_", " ")}</span> : null}</th>
          <td className="p-3 text-muted">{unitLabel(row.unit)}</td>
          {data.listings.map(item => { const cell = own(row.values, item.listing_id); return <td key={item.listing_id} className="p-3 text-right tabular-nums">{cell ? <>{cellText(row.metric_id, row.unit, cell)}{cell.status !== "AVAILABLE" ? <span className="block text-xs font-normal text-muted">{why(cell.reason)}</span> : null}</> : "N/A"}</td>; })}
        </tr>)}</tbody>
      </table>
    </div>
    {unavailable.length ? <details className="rounded-xl border border-border bg-surface p-4"><summary className="min-h-11 cursor-pointer py-2">Why are some values N/A? ({unavailable.length})</summary><ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{unavailable.map(item => <li key={item.key} className="break-words">{item.text}</li>)}</ul></details> : null}
    {uncodedNotes(data).length ? <ul className="list-disc space-y-1 pl-5 text-sm text-muted">{uncodedNotes(data).map(note => <li key={note}>{note}</li>)}</ul> : null}
  </div>;
}
