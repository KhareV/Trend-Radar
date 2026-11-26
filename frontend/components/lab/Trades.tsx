"use client";
import { useState } from "react";
import type { Report, Sim } from "@/lib/lab/api";
import { asNum, asStr, dec, istDate, utcIst, words } from "@/lib/lab/format";
import type { Json } from "@/lib/lab/parse";
import { Live, Note, Region, Section, Th, btn, cell } from "./ui";

const PAGE = 100;
function Paged<T>({ rows, label, render, head, min }: { rows: T[]; label: string; render: (r: T, i: number) => React.ReactNode; head: React.ReactNode; min: number }) {
  const [n, setN] = useState(PAGE);
  if (!rows.length) return <p className="text-sm text-muted">No {label.toLowerCase()} in this window.</p>;
  return <><Region label={label} min={min}><thead><tr>{head}</tr></thead><tbody>{rows.slice(0, n).map(render)}</tbody></Region>
    <div className="flex flex-wrap items-center gap-3"><p className="text-sm" role="status">Showing {Math.min(n, rows.length)} of {rows.length} {label.toLowerCase()}.</p>{n < rows.length && <button type="button" className={btn} onClick={() => setN(n + PAGE)}>{`Show ${Math.min(PAGE, rows.length - n)} more ${label.toLowerCase()}`}</button>}</div></>;
}
const T = ({ v }: { v: Json | undefined }) => <td className={`${cell} break-words`}>{utcIst(asStr(v))}</td>;

export function Trades({ report }: { report: Report }) {
  const s = report.strategy as Sim, { orders, fills, events, truncated } = s.ledger;
  const rejected = orders.filter(o => /REJECT/.test(asStr(o.status)));
  return <div className="min-w-0 space-y-5">
    <Section id="tr-head" title="Ledger" hint="Every order the simulation placed, every fill it produced and every corporate action it applied. Times are the exact UTC instant with the India local date and time beside it; sessions are India exchange sessions.">
      {!report.label.endsWith("|TEST") && <Note>SELECTED ON VALIDATION: not an unbiased estimate</Note>}
      <p className="text-sm">{orders.length} orders ({rejected.length} rejected), {fills.length} fills, {events.length} corporate-action events. {truncated ? "The server truncated this ledger; later rows are not shown." : "The ledger is complete for this window."}</p>
      <p className="text-sm text-muted">Fill prices are modelled (a bar’s open or close plus slippage) and quantities are clipped to a share of the bar’s volume; they are not observed executions.</p>
      <Live>{rejected.length ? `${rejected.length} orders were rejected; they are listed with their reasons.` : ""}</Live>
    </Section>
    <Section id="tr-orders" title="Orders">
      <Paged rows={orders} label="Orders" min={1100} head={<><Th>Listing</Th><Th>Side</Th><Th>Status</Th><Th>Reason</Th><Th>Requested</Th><Th>Filled</Th><Th>Signal known at</Th><Th>Eligible to execute at</Th><Th>Execution session</Th></>}
        render={(o, i) => <tr key={i} className="border-t border-border"><Th scope="row">{asStr(o.listing_id)}</Th><td className={cell}>{words(asStr(o.side))}</td><td className={cell}>{words(asStr(o.status))}</td><td className={cell}>{words(asStr(o.reason)) || "undefined (not reported)"}</td><td className={cell}>{dec(o.requested_qty, 0)}</td><td className={cell}>{dec(o.filled_qty, 0)}</td>
          <T v={o.signal_known_at} /><T v={o.eligible_execution_at} /><td className={cell}>{asStr(o.exec_session)}</td></tr>} />
    </Section>
    <Section id="tr-fills" title="Fills">
      <Paged rows={fills} label="Fills" min={1300} head={<><Th>Listing</Th><Th>Kind</Th><Th>Side</Th><Th>Quantity</Th><Th>Price</Th><Th>Notional</Th><Th>Charges</Th><Th>Tax</Th><Th>Slippage (bps)</Th><Th>Participation</Th><Th>Fill time</Th><Th>Session</Th></>}
        render={(f, i) => <tr key={i} className="border-t border-border"><Th scope="row">{asStr(f.listing_id)}</Th><td className={cell}>{words(asStr(f.kind))}</td><td className={cell}>{words(asStr(f.side))}</td><td className={cell}>{dec(f.qty, 0)}</td><td className={cell}>{dec(f.price, 4)}</td><td className={cell}>{dec(f.notional, 2)}</td>
          <td className={cell}>{dec((f.charges as Record<string, Json> | undefined)?.total, 2)}</td><td className={cell}>{dec(f.tax, 2)}</td><td className={cell}>{dec(f.slippage_bps, 2)}</td><td className={cell}>{asNum(f.participation) === null ? "undefined (not reported)" : `${((asNum(f.participation) as number) * 100).toFixed(1)}%`}</td><T v={f.fill_time} /><td className={cell}>{asStr(f.exec_session)} <span className="text-muted">(IST {istDate(asStr(f.fill_time))})</span></td></tr>} />
    </Section>
    <Section id="tr-events" title="Corporate actions applied">
      <Paged rows={events} label="Corporate-action events" min={760} head={<><Th>Session</Th><Th>Listing</Th><Th>Type</Th><Th>Ratio</Th><Th>Shares before</Th><Th>Shares after</Th><Th>Cash effect</Th><Th>Revision</Th></>}
        render={(e, i) => <tr key={i} className="border-t border-border"><Th scope="row">{asStr(e.session)}</Th><td className={cell}>{asStr(e.listing_id)}</td><td className={cell}>{words(asStr(e.type))}</td><td className={cell}>{asStr(e.ratio) || "undefined (not reported)"}</td><td className={cell}>{dec(e.shares_before, 0)}</td><td className={cell}>{dec(e.shares_after, 0)}</td><td className={cell}>{dec(e.cash_effect, 2)}</td><td className={cell}>{asStr(e.revision_id)}</td></tr>} />
      {(s.skipped_decisions.length > 0 || s.unfilled_decisions.length > 0) && <p className="break-words text-sm">Skipped decisions: {s.skipped_decisions.length}; decisions that produced no fill: {s.unfilled_decisions.length}. <code className="break-all font-mono text-xs">{JSON.stringify([...s.skipped_decisions, ...s.unfilled_decisions]).slice(0, 1500)}</code></p>}
    </Section>
  </div>;
}
