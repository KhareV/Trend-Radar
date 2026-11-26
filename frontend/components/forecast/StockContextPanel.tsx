"use client";

import { useEffect, useState } from "react";
import { fetchStockContext, type ContextItem, type StockContext } from "@/lib/v2legacy";

const SIGNED = new Set(["mom21", "mom63", "mom126", "mom12_1", "rev5", "dist_low252", "ma50_gap", "ma50_200_gap", "volume_trend", "sec_mom63", "rel_mom63", "rel_mom126", "rel_mom12_1", "dp_surge", "dp_signed21", "skew63"]);

function fmt(it: ContextItem): string {
  const v = it.value;
  if (v == null || !Number.isFinite(v)) return "—";
  const sign = SIGNED.has(it.key) && v > 0 ? "+" : "";
  switch (it.unit) {
    case "pct": return `${sign}${(100 * v).toFixed(1)}%`;
    case "ann": return `${(100 * v).toFixed(1)}%`;
    case "pp": return `${sign}${v.toFixed(1)} pp`;
    case "inr": return `₹${(v / 1e7).toLocaleString("en-IN", { maximumFractionDigits: 1 })} crore`;
    default: return Number.isInteger(v) ? `${v}` : `${sign}${v.toFixed(2)}`;
  }
}

const ist = (s: string) => s.replace("T", " ");

/** Measured inputs of one stock (research data, context only): the values the research system computes at the latest session, each with its
 * percentile among the eligible stocks, recent exchange announcements and an anonymous insider-trading summary. Nothing here is a forecast. */
export default function StockContextPanel({ ticker }: { ticker: string }) {
  const [ctx, setCtx] = useState<StockContext | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let live = true;
    setCtx(null); setError(false);
    fetchStockContext(ticker).then(c => live && setCtx(c)).catch(() => live && setError(true));
    return () => { live = false; };
  }, [ticker]);

  const groups = new Map<string, ContextItem[]>();
  for (const it of ctx?.items ?? []) groups.set(it.group, [...(groups.get(it.group) ?? []), it]);

  return (
    <section aria-labelledby="ctx-h" className="rounded-xl border border-border bg-surface p-5" data-testid="stock-context">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="ctx-h" className="text-xs font-semibold uppercase tracking-wider text-muted">Measured inputs (research data)</h2>
        {ctx?.state === "AVAILABLE" && <p className="text-xs text-muted">As of the {ctx.as_of_session} close · sector: {ctx.sector}{ctx.eligible ? "" : " · not eligible for the research ranking at this session"}</p>}
      </div>
      {error ? <p className="mt-2 text-sm text-muted">The measured inputs are unavailable right now.</p>
        : !ctx ? <p className="mt-2 text-sm text-muted" role="status">Loading…</p>
        : ctx.state !== "AVAILABLE" ? <p className="mt-2 text-sm text-muted">{ctx.reason}</p>
        : (
          <>
            <p className="mt-2 text-sm text-muted">The values the research models compute for this stock. The percentile ranks the value among the eligible stocks (100 = the highest value, which is not the same as the best). Context only: none of these is a forecast or advice.</p>
            <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
              {[...groups.entries()].map(([group, items]) => (
                <div key={group} className="overflow-x-auto rounded-lg border border-border">
                  <table className="w-full text-sm">
                    <caption className="px-3 pt-3 text-left text-sm font-semibold">{group}</caption>
                    <thead><tr className="text-xs text-muted"><th scope="col" className="px-3 py-2 text-left font-normal">Measure</th><th scope="col" className="px-3 py-2 text-right font-normal">Value</th><th scope="col" className="px-3 py-2 text-right font-normal">Percentile</th></tr></thead>
                    <tbody>
                      {items.map(it => (
                        <tr key={it.key} className="border-t border-border align-top">
                          <th scope="row" className="px-3 py-2 text-left font-normal">{it.label}{it.meaning && <span className="block text-xs text-muted">{it.meaning}</span>}</th>
                          <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{fmt(it)}</td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            {it.percentile == null ? "—" : (
                              <span className="inline-flex items-center justify-end gap-2">
                                <span aria-hidden className="hidden h-1.5 w-16 overflow-hidden rounded bg-surface-2 sm:inline-block"><span className="block h-full bg-accent" style={{ width: `${it.percentile}%` }} /></span>
                                {it.percentile.toFixed(0)}
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
            </div>

            <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-2">
              <div>
                <h3 className="text-sm font-semibold">Latest exchange announcements</h3>
                {ctx.announcements?.length ? (
                  <ul className="mt-2 space-y-2 text-sm" data-testid="announcements">
                    {ctx.announcements.map((a, i) => (
                      <li key={i} className="rounded border border-border p-2">
                        <p className="text-xs text-muted">{ist(a.time_ist)} IST · {a.category || "Announcement"}</p>
                        <p className="mt-0.5">{a.subject || "No subject line in the record."}</p>
                      </li>
                    ))}
                  </ul>
                ) : <p className="mt-2 text-sm text-muted">No announcement of this issuer is in the local store.</p>}
                <p className="mt-2 text-xs text-muted">From the exchange&apos;s corporate-announcement feed as stored on this machine; the subject is shortened. Shown as context: announcements did not improve the research models in the historical tests.</p>
              </div>
              <div>
                <h3 className="text-sm font-semibold">Insider-trading disclosures, last {ctx.insider_trading?.days ?? 180} days</h3>
                {!ctx.insider_trading ? <p className="mt-2 text-sm text-muted">No insider-trading disclosures of this issuer are stored on this machine.</p>
                  : ctx.insider_trading.groups.length === 0 ? <p className="mt-2 text-sm text-muted">None between {ctx.insider_trading.from} and {ctx.insider_trading.to} ({ctx.insider_trading.disclosures_on_record} disclosures on record in total).</p>
                  : (
                    <div className="mt-2 overflow-x-auto rounded border border-border">
                      <table className="w-full text-sm">
                        <caption className="sr-only">Insider-trading disclosures by person category and mode, {ctx.insider_trading.from} to {ctx.insider_trading.to}</caption>
                        <thead><tr className="text-xs text-muted"><th scope="col" className="px-3 py-2 text-left font-normal">Who</th><th scope="col" className="px-3 py-2 text-left font-normal">Mode</th><th scope="col" className="px-3 py-2 text-right font-normal">Disclosures</th><th scope="col" className="px-3 py-2 text-right font-normal">Shares</th><th scope="col" className="px-3 py-2 text-right font-normal">Value</th></tr></thead>
                        <tbody>{ctx.insider_trading.groups.map((g, i) => (
                          <tr key={i} className="border-t border-border">
                            <td className="px-3 py-2">{g.category}</td><td className="px-3 py-2">{g.mode}</td>
                            <td className="px-3 py-2 text-right tabular-nums">{g.disclosures}</td>
                            <td className="px-3 py-2 text-right tabular-nums">{Math.round(g.shares).toLocaleString("en-IN")}</td>
                            <td className="px-3 py-2 text-right tabular-nums">₹{(g.value_inr / 1e7).toLocaleString("en-IN", { maximumFractionDigits: 2 })} crore</td>
                          </tr>
                        ))}</tbody>
                      </table>
                    </div>
                  )}
                <p className="mt-2 text-xs text-muted">Exchange insider-trading disclosures (SEBI PIT), summarised by person category and transaction mode, without names. Promoter purchases were too few to test as a forecasting signal (underpowered).</p>
              </div>
            </div>
            <p className="mt-4 border-t border-border pt-3 text-xs text-muted">Sources: {Object.values(ctx.sources ?? {}).join(" · ")}. Built {ctx.built_utc?.replace("T", " ").replace("+00:00", " UTC")}.</p>
          </>
        )}
    </section>
  );
}
