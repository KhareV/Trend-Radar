"use client";

import Link from "next/link";

/** The forecast section of a stock page. It shows a forecast ONLY when a validated model produced one; none exists, so it says so, and points to the
 * experimental research outputs further down the page (which are labelled as such). It never shows an invented number. */
export default function ForecastCard({ composite }: { composite: number | null | undefined }) {
  return (
    <section aria-label="Forecast" className="rounded-xl border border-border bg-surface p-5 shadow-card">
      <div className="flex items-start justify-between gap-3">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-muted">Forecast</h2>
        <Link href="/forecasts" className="text-xs text-accent underline">How forecasts work</Link>
      </div>
      <p className="mt-3 text-sm"><span className="rounded border border-border px-2 py-0.5 text-xs text-muted">No valid forecast</span></p>
      <p className="mt-3 text-sm text-muted">
        No model of this workstation has passed its tests on unseen dates. The long-history studies (daily prices from 2007) found no validated forecast of a
        stock&apos;s return. Further down, the <a href="#research-forecast" className="text-accent underline">research forecast</a> shows an experimental
        20-session return range and research ranks, and the measured inputs behind them; each is labelled with its evidence.
      </p>
      <p className="mt-3 border-t border-border pt-3 text-sm">
        Historical technical score: <strong className="tabular-nums">{composite == null ? "—" : `${composite.toFixed(1)} / 100`}</strong>
        <span className="text-muted"> — a ranking of past price behaviour. It is not a forecast and not an expected return.</span>
      </p>
    </section>
  );
}
