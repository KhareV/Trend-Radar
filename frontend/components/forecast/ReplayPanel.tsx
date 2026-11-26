"use client";

import type { ReplayAccuracyUniverse, ReplayPaired, ReplayView } from "@/lib/v2legacy";

const pc = (x: number | null | undefined, d = 3) => (typeof x === "number" && Number.isFinite(x) ? `${x >= 0 ? "+" : ""}${(x * 100).toFixed(d)}%` : "—");
const lg = (x: number | null | undefined) => (typeof x === "number" && Number.isFinite(x) ? `${x >= 0 ? "+" : ""}${x.toFixed(4)}` : "—");
const pp = (x: number | null | undefined, d = 2) => (typeof x === "number" && Number.isFinite(x) ? `${x >= 0 ? "+" : ""}${x.toFixed(d)}%` : "—");
const num = (x: number | null | undefined, d = 2) => (typeof x === "number" && Number.isFinite(x) ? x.toFixed(d) : "—");
const cr = (x: number | null | undefined) => (typeof x === "number" && Number.isFinite(x) ? `₹${x.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} crore` : "—");
const pps = (x: number | null | undefined, d = 2) => (typeof x === "number" && Number.isFinite(x) ? `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(d)} pp` : "—");
const FC_ORDER = ["R_BASE", "R_EARN", "ZERO", "HIST_MEAN"];
const PAIR_ORDER: [string, string][] = [["R_EARN vs R_BASE", "model with earnings against the model without"], ["R_EARN vs ZERO", "model with earnings against a forecast of zero"], ["R_EARN vs HIST_MEAN", "model with earnings against the historical average"], ["R_BASE vs ZERO", "model without earnings against a forecast of zero"]];

function AccuracyBlock({ a, label }: { a: ReplayAccuracyUniverse; label: string }) {
  const base = a.forecasts.R_BASE;
  const cm = a.common_move.R_BASE;
  return (
    <div data-testid={`accuracy-${label}`} className="space-y-1">
      <h5 className="text-sm font-medium">{label === "ALL" ? "All eligible stocks in the 499-name store" : "250 most traded stocks in the 499-name store"}: {a.dates} weekly dates, {a.first} to {a.last}; about {Math.round(a.stocks_per_date.scored_mean)} stocks per date with an outcome ({(a.stocks_per_date.coverage_of_eligible_with_outcome * 100).toFixed(1)}% of eligible), {Math.round(a.stocks_per_date.with_as_filed_earnings_mean)} with an as-filed result</h5>
      <div role="region" aria-label={`Typical error of each forecast, ${label}, scroll for more columns`} tabIndex={0} className="overflow-x-auto rounded border border-border">
        <table className="w-full min-w-[520px] text-left text-sm">
          <caption className="sr-only">Mean absolute error, signed bias and root mean squared error of each 20-session return forecast, in percentage points</caption>
          <thead><tr className="border-b border-border"><th scope="col" className="p-2">Forecast</th><th scope="col" className="p-2">Typical miss (mean absolute error)</th><th scope="col" className="p-2">Signed bias</th><th scope="col" className="p-2">Root mean squared error</th></tr></thead>
          <tbody>{FC_ORDER.map(k => a.forecasts[k] && (
            <tr key={k} className="border-b border-border"><th scope="row" className="p-2 font-medium">{a.forecasts[k].label}</th><td className="p-2 tabular-nums" data-testid={`mae-${label}-${k}`}>{num(a.forecasts[k].mae_pp, 2)} pp</td><td className="p-2 tabular-nums">{pps(a.forecasts[k].bias_pp)}</td><td className="p-2 tabular-nums">{num(a.forecasts[k].rmse_pp, 2)} pp</td></tr>))}
          </tbody>
        </table>
      </div>
      <div role="region" aria-label={`Paired differences in typical miss, ${label}, scroll for more columns`} tabIndex={0} className="overflow-x-auto rounded border border-border">
        <table className="w-full min-w-[520px] text-left text-sm">
          <caption className="sr-only">Paired difference in mean absolute error with a 95% interval that allows for overlapping 20-session outcomes</caption>
          <thead><tr className="border-b border-border"><th scope="col" className="p-2">Comparison</th><th scope="col" className="p-2">Smaller miss by</th><th scope="col" className="p-2">95% interval</th><th scope="col" className="p-2">Dates better</th></tr></thead>
          <tbody>{PAIR_ORDER.map(([k, t]) => a.paired[k] && (
            <tr key={k} className="border-b border-border"><th scope="row" className="p-2 font-medium">{t}</th><td className="p-2 tabular-nums">{pps(a.paired[k].mae_improvement_pp, 3)}</td><td className="p-2 tabular-nums">{pps(a.paired[k].ci95_block_pp[0], 3)} to {pps(a.paired[k].ci95_block_pp[1], 3)}</td><td className="p-2 tabular-nums">{(a.paired[k].share_of_dates_better * 100).toFixed(0)}%</td></tr>))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted" data-testid={`shared-${label}`}>{(cm.share_of_squared_error_from_missing_the_shared_move * 100).toFixed(0)}% of the squared error of the model without earnings came from missing the move that many stocks shared on the same date; if that shared move had been known exactly, its typical miss would have fallen from {num(base.mae_pp, 2)} to {num(cm.mae_pp_if_shared_move_were_known, 2)} percentage points, and the rest is stock-specific. A difference of {num(a.meaningful_pp, 2)} percentage points was fixed in advance as meaningful.</p>
    </div>
  );
}
const VERDICT: Record<string, string> = { DEVELOPMENT_SUPPORTIVE: "Supportive in development", FUTILE: "Futile", INCONCLUSIVE: "Inconclusive", NOT_EVALUABLE: "Not evaluable" };
const UNI: Record<string, string> = { ALL: "All eligible stocks (499-name store)", TOP250: "The 250 most traded of them" };
const CONTROL: Record<string, string> = { "R_EARN vs R_BASE": "earnings model against the model without earnings", "R_EARN vs R_AVAIL": "against a model that only knows a filing exists", "R_EARN vs R_SHUF": "against earnings content shuffled across stocks" };

function row(label: string, t: ReplayPaired | undefined) {
  if (!t) return null;
  return (
    <tr key={label} className="border-b border-border">
      <th scope="row" className="p-2 text-left font-medium">{label}</th>
      <td className="p-2 tabular-nums">{pc(t.relative)}</td>
      <td className="p-2 tabular-nums">{pc(t.ci95_block_relative?.[0])} to {pc(t.ci95_block_relative?.[1])}</td>
      <td className="p-2 tabular-nums">{t.stack?.p_max == null ? "—" : t.stack.p_max.toFixed(3)}</td>
      <td className="p-2 tabular-nums">{t.rank_ic_diff ? `${t.rank_ic_diff.mean >= 0 ? "+" : ""}${t.rank_ic_diff.mean.toFixed(4)}` : "—"}</td>
    </tr>
  );
}

/** Historical replay of as-filed earnings inside a simple return model: the aggregate over every eligible past date, and (on its own stock) one dated example with its excluded later release. Never a forecast. */
export default function ReplayPanel({ replay, ticker, onOpen }: { replay: ReplayView; ticker: string; onOpen?: (t: string) => void }) {
  const a = replay.aggregate;
  const ex = replay.example;
  return (
    <section aria-label="Historical replay" className="space-y-3 rounded border border-border p-3" data-testid="replay">
      <h3 className="text-sm font-semibold">Historical replay: did filed company results improve a return model?</h3>
      <p role="note" className="text-sm font-medium" data-testid="replay-label">{a.label}. Made today on past dates whose outcomes are known; it is not a forecast, not part of the weekly records and not a confirmation. Verdict of the pre-registered rule: <span data-testid="replay-verdict">{VERDICT[a.decision.verdict] ?? a.decision.verdict}</span>.</p>
      <p className="text-xs text-muted">{a.question} Target and unit: {a.target}. A predicted log return of 0.02 means about +2.0%.</p>
      {a.audit && (
        <div className="space-y-1 rounded border border-border bg-surface p-3" data-testid="replay-audit">
          <h4 className="text-sm font-semibold">Data audit of {a.audit.audited}: what was checked and what changed</h4>
          <p className="text-xs text-muted" data-testid="audit-corrections">Price-basis defects were verified against the exchange&apos;s own daily bars in {a.audit.corrections.length} securities ({a.audit.corrections.map(c => `${c.ticker.replace(".NS", "")} ${c.date}, ratio ${c.ratio}`).join("; ")}): the price source applied the corporate action one session early, which created a false one-day fall in the older series. This page shows the corrected replay; the original run is kept.</p>
          <ul className="list-disc pl-5 text-xs text-muted">
            <li data-testid="audit-verdict">Earnings error reduction (all stocks) {num(a.audit.relative_error_reduction_pct.ALL?.[0], 3)}% before, {num(a.audit.relative_error_reduction_pct.ALL?.[1], 3)}% after; the registered label moved from {VERDICT[a.audit.verdict_before] ?? a.audit.verdict_before} to {VERDICT[a.audit.verdict_after] ?? a.audit.verdict_after}. The bound that decides it, across {a.audit.futility_bound_pct.seeds} bootstrap seeds, lies in {num(a.audit.futility_bound_pct.before[0], 3)}–{num(a.audit.futility_bound_pct.before[1], 3)}% before and {num(a.audit.futility_bound_pct.after[0], 3)}–{num(a.audit.futility_bound_pct.after[1], 3)}% after, against the {num(a.audit.futility_bound_pct.margin, 3)}% margin ({a.audit.futility_bound_pct.seeds_below_margin_after} of {a.audit.futility_bound_pct.seeds} seeds below). The size of the effect barely moved.</li>
            <li data-testid="audit-gain">Gain of the earnings model over the historical average: {num(a.audit.gain_over_hist_mean_pp.ALL?.[0], 4)} pp before, {num(a.audit.gain_over_hist_mean_pp.ALL?.[1], 4)} pp after (all stocks). Typical miss of the model with earnings: {num(a.audit.typical_miss_pp.ALL?.R_EARN?.[0], 3)} pp before, {num(a.audit.typical_miss_pp.ALL?.R_EARN?.[1], 3)} pp after.</li>
            <li data-testid="audit-remaining">Rows still flagged or unresolved ({a.audit.remaining_max_change_pp.ALL?.all_flagged_rows} flagged, {a.audit.remaining_max_change_pp.ALL?.unresolved_break_rows} crossing an unresolved break) could change that gain by at most {num(a.audit.remaining_max_change_pp.ALL?.all_flagged_vs_hist_mean, 4)} pp, whatever their true outcomes.</li>
            <li data-testid="audit-momentum">Top-20 stocks by the earnings model against simple 12-1 month momentum (all stocks, {a.audit.top20_vs_simple_momentum.ALL?.after.dates} dates): {num(a.audit.top20_vs_simple_momentum.ALL?.after.mean_return_pct.R_EARN, 2)}% against {num(a.audit.top20_vs_simple_momentum.ALL?.after.mean_return_pct.MOM, 2)}% mean 20-session return; paired difference {pps(a.audit.top20_vs_simple_momentum.ALL?.after.earnings_minus_momentum_pp.mean_diff_pp)} (interval {pps(a.audit.top20_vs_simple_momentum.ALL?.after.earnings_minus_momentum_pp.ci95_block_pp[0])} to {pps(a.audit.top20_vs_simple_momentum.ALL?.after.earnings_minus_momentum_pp.ci95_block_pp[1])}).</li>
          </ul>
          <p className="text-xs text-muted">{a.audit.unresolved}</p>
        </div>
      )}
      {a.accuracy && (
        <div className="space-y-2 rounded border border-border bg-surface p-3" data-testid="replay-accuracy">
          <h4 className="text-sm font-semibold">How far off were the predicted returns? (historical sample)</h4>
          <p className="text-xs text-muted">{a.accuracy.units}. {a.accuracy.error_definition}.</p>
          {/* Frozen benchmark figure (TR_LIQ250_BENCHMARK_V2): date-balanced MAE of the matured historical median = 8.236246 pp, from
              agg-all-signals-a1/results.json E1_POINT.mae.MEDIAN (sha256 3b56f599...), reproduced in clockfix-r1/repro.json. A fixed historical fact, not read from live data. */}
          <p className="text-xs text-muted" data-testid="benchmark-note">On the separate point-in-time liquid-250 benchmark (the 250 most traded stocks as known on each of the same 407 dates, next open to the 20th close), the historical median missed by 8.24 percentage points.</p>
          {Object.entries(a.accuracy.universes).map(([u, acc]) => <AccuracyBlock key={u} a={acc} label={u} />)}
        </div>
      )}
      {Object.entries(a.universes).map(([u, r]) => (
        <div key={u} data-testid={`replay-${u}`}>
          <h4 className="text-sm font-medium">{UNI[u] ?? u}: {r.matched_origins} weekly dates, {r.first} to {r.last}</h4>
          <p className="text-xs text-muted">Results of {r.counts.distinct_filing_versions_published_in_window.toLocaleString("en-IN")} filing versions from {r.counts.distinct_issuers_with_filings} issuers entered {r.counts.distinct_matched_stocks} stocks; on average {Math.round(r.counts.mean_matched_per_origin)} of {Math.round(r.counts.mean_eligible_per_origin)} eligible stocks had an as-filed result at a date.</p>
          <div role="region" aria-label={`Replay comparison, ${UNI[u] ?? u}, scroll for more columns`} tabIndex={0} className="mt-1 overflow-x-auto rounded border border-border">
            <table className="w-full min-w-[560px] text-left text-sm">
              <caption className="sr-only">Relative reduction of the squared prediction error of the cross-sectional return, with interval and p-value</caption>
              <thead><tr className="border-b border-border"><th scope="col" className="p-2">Comparison</th><th scope="col" className="p-2">Error reduction</th><th scope="col" className="p-2">95% interval</th><th scope="col" className="p-2">Conservative p</th><th scope="col" className="p-2">Rank correlation change</th></tr></thead>
              <tbody>{Object.entries(CONTROL).map(([k, label]) => row(label, r.paired_primary[k]))}</tbody>
            </table>
          </div>
          <p className="mt-1 text-xs text-muted">The practical improvement margin fixed in advance was a 0.100% reduction. Smallest reduction detectable here at 80% power: {pc(r.paired_primary["R_EARN vs R_BASE"]?.mde_relative_80pct_one_sided_05)}. Top-20 average 20-session return, earnings model {pp(r.top20.R_EARN?.mean_m1 * 100)} against {pp(r.top20.R_BASE?.mean_m1 * 100)} without; paired difference {pp(r.top20_paired_m1_earn_minus_base.mean_diff * 100)} (interval {pp(r.top20_paired_m1_earn_minus_base.ci95_block[0] * 100)} to {pp(r.top20_paired_m1_earn_minus_base.ci95_block[1] * 100)}). Net of costs and a 25 lakh book, {pp(r.net_execution_kept_panel.annualised_net.R_EARN * 100, 1)} a year against {pp(r.net_execution_kept_panel.annualised_net.R_BASE * 100, 1)}; the paired difference over the same period has a 95% interval of {pp(r.net_execution_kept_panel.paired_annualised_earn_minus_base.ci95_block[0] * 100, 1)} to {pp(r.net_execution_kept_panel.paired_annualised_earn_minus_base.ci95_block[1] * 100, 1)} a year.</p>
        </div>
      ))}
      {ex ? (
        <div className="space-y-2 rounded border border-border bg-surface p-3" data-testid="replay-example">
          <h4 className="text-sm font-semibold">Dated example: {ex.issuer}, decision at the close of {ex.origin_session}</h4>
          <p role="note" className="text-xs text-muted">{ex.label} Chosen by a rule fixed before any prediction was viewed: {ex.selection.rule} ({ex.selection.candidates} candidates, number {ex.selection.chosen_index + 1}).</p>
          <ul className="list-disc pl-5 text-sm">
            <li><span className="font-medium">Cutoff:</span> {ex.timeline.decision_cutoff_ist}. Entry at the open of {ex.timeline.entry_session}, exit at the close of {ex.timeline.exit_session}. Training labels admitted up to the origin of {ex.timeline.last_training_label_origin} (exit {ex.timeline.last_training_label_exit_session}); {ex.timeline.training_rows.toLocaleString("en-IN")} stock-date rows. {ex.timeline.outcome_read_after_predictions_persisted ? "The predictions were stored before any outcome was read." : ""}</li>
            <li data-testid="replay-source"><span className="font-medium">Filing available at the cutoff:</span> document {ex.source_facts.document_id}, {ex.source_facts.basis}, {ex.source_facts.period}, published {ex.source_facts.published_ist} IST (first usable at the close of {ex.source_facts.assigned_session}). Revenue {cr(ex.source_facts.revenue_crore)} against {cr(ex.source_facts.year_ago_base.revenue_crore)} a year earlier; profit {cr(ex.source_facts.net_profit_crore)} against {cr(ex.source_facts.year_ago_base.net_profit_crore)}. Year-ago base: {ex.source_facts.year_ago_base.source ?? "not available"}. Features: revenue growth {pc(ex.source_facts.features_at_cutoff.e_rev_yoy, 1)}, profit growth {pc(ex.source_facts.features_at_cutoff.e_np_yoy, 1)}, margin {pc(ex.source_facts.features_at_cutoff.e_margin, 1)}.</li>
            <li data-testid="replay-excluded"><span className="font-medium">Later release, excluded:</span> {ex.excluded_release.period}, revenue {cr(ex.excluded_release.revenue_crore)}, profit {cr(ex.excluded_release.net_profit_crore)}. {ex.excluded_release.why_excluded}</li>
          </ul>
          <div role="region" aria-label="Replay predictions, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border">
            <table className="w-full min-w-[560px] text-left text-sm" data-testid="replay-predictions">
              <caption className="sr-only">Predicted 20-session log return and rank of this stock for each model</caption>
              <thead><tr className="border-b border-border"><th scope="col" className="p-2">Model</th><th scope="col" className="p-2">Predicted log return</th><th scope="col" className="p-2">Same as a simple return</th><th scope="col" className="p-2">Rank among eligible</th><th scope="col" className="p-2">Typical miss of this model, all dates</th></tr></thead>
              <tbody>{ex.predictions.map(m => (
                <tr key={m.model} className="border-b border-border"><th scope="row" className="p-2 font-medium">{m.description}</th><td className="p-2 tabular-nums">{lg(m.predicted_log_return)}</td><td className="p-2 tabular-nums">{pp(m.predicted_simple_return_percent)}</td><td className="p-2 tabular-nums">{m.rank} of {m.of} (percentile {num(m.percentile, 1)})</td><td className="p-2 tabular-nums" data-testid={`typical-${m.model}`}>{a.accuracy?.universes.ALL?.forecasts[m.model] ? `${num(a.accuracy.universes.ALL.forecasts[m.model].mae_pp, 2)} pp` : "not scored"}</td></tr>))}
              </tbody>
            </table>
          </div>
          <p className="text-sm" data-testid="replay-outcome"><span className="font-medium">What happened:</span> {pp(ex.outcome.realised_simple_return_percent)} over the 20 sessions (log {lg(ex.outcome.realised_log_return)}; adjusted open {num(ex.outcome.entry_open_adjusted)} on {ex.outcome.entry_session}, adjusted close {num(ex.outcome.exit_close_adjusted)} on {ex.outcome.exit_session}). Realised rank {ex.outcome.cross_sectional_rank} of {ex.outcome.of} (percentile {num(ex.outcome.cross_sectional_percentile, 1)}); the median stock returned {pp(ex.outcome.universe_median_simple_return_percent)}. Absolute error in log units: {num(ex.paired_comparison.abs_error_log_R_BASE, 4)} without earnings, {num(ex.paired_comparison.abs_error_log_R_EARN, 4)} with; the earnings model was {ex.paired_comparison.earnings_model_closer ? "closer" : "not closer"} here. {ex.paired_comparison.note}.</p>
          <p className="text-sm" data-testid="replay-range"><span className="font-medium">Price-only range, shown under its own name:</span> {ex.price_only_range.model}. 90% range {pp(ex.price_only_range.simple_return_percent[0], 1)} to {pp(ex.price_only_range.simple_return_percent[4], 1)}; the realised {pp(ex.price_only_range.realised_simple_return_percent, 1)} fell {ex.price_only_range.realised_position}.</p>
          <p className="text-xs text-muted">{ex.not_run}</p>
        </div>
      ) : replay.example_ticker ? (
        <p className="text-sm" data-testid="replay-example-pointer">The dated example is {replay.example_ticker.replace(".NS", "")}, decision of {replay.example_origin}. {ticker !== replay.example_ticker ? (onOpen ? <button type="button" onClick={() => onOpen(replay.example_ticker as string)} className="ml-1 rounded-md border border-border bg-surface-2 px-2 py-1 text-xs hover:text-text">Open the example</button> : <a href={`/stock/${encodeURIComponent((replay.example_ticker as string).replace(".NS", ""))}`} className="ml-1 underline">Open the example</a>) : null}</p>
      ) : null}
    </section>
  );
}
