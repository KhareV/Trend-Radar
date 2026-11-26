"use client";

import { useEffect, useState } from "react";
import { fetchStockForecast, type StockForecast, type StockForecastHistory } from "@/lib/v2legacy";
import ReplayPanel from "./ReplayPanel";

const pct = (x: number | null | undefined, d = 1) => (typeof x === "number" && Number.isFinite(x) ? `${x >= 0 ? "+" : ""}${x.toFixed(d)}%` : "—");
const rank = (x: number | null | undefined) => (typeof x === "number" && Number.isFinite(x) ? x.toFixed(0) : "—");
function ist(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : `${d.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false })} IST`;
}
const dayTxt = (s: string | null | undefined) => (s ? s : "—");
const VERDICT: Record<string, string> = { NOT_SUPPORTED: "Not supported", PROMISING_UNCONFIRMED: "Promising, unconfirmed", FUTILE: "Futile", INCONCLUSIVE: "Inconclusive", MISCALIBRATED: "Miscalibrated", DEVELOPMENT_SUPPORTIVE: "Supportive in development data only", NOT_EVALUABLE: "Not evaluable" };
const GRADE: Record<string, string> = { PROSPECTIVE_SHADOW: "recorded before the entry (prospective)", SHADOW_ENTRY_KNOWN: "recorded after the entry (not prospective)" };
const STATE_TEXT: Record<StockForecast["state"], string> = {
  AVAILABLE: "Experimental research forecast. Not validated.",
  EXPIRED: "Expired forecast: the exit date of every forecast head has passed.",
  NOT_IN_RESEARCH_UNIVERSE: "No forecast: this stock is not in the research universe.",
  UNAVAILABLE: "Forecast unavailable: a required input is missing.",
};

function RangeBar({ q, base }: { q: number[]; base: number[] | null }) {
  const all = [...q, ...(base ?? []), 0];
  const lo = Math.min(...all), hi = Math.max(...all), span = hi - lo || 1;
  const pos = (x: number) => `${(((x - lo) / span) * 100).toFixed(2)}%`;
  const w = (a: number, b: number) => `${(((b - a) / span) * 100).toFixed(2)}%`;
  return (
    <div role="img" aria-label={`Experimental range of the return: 90% range ${pct(q[0])} to ${pct(q[4])}, 50% range ${pct(q[1])} to ${pct(q[3])}, middle ${pct(q[2])}. Zero return is marked.`} className="relative h-10 rounded bg-surface-2">
      <div className="absolute top-3 h-4 rounded bg-border" style={{ left: pos(q[0]), width: w(q[0], q[4]) }} />
      <div className="absolute top-2 h-6 rounded bg-accent/50" style={{ left: pos(q[1]), width: w(q[1], q[3]) }} />
      <div className="absolute top-1 h-8 w-0.5 bg-text" style={{ left: pos(q[2]) }} />
      <div className="absolute top-0 h-10 w-px border-l border-dashed border-muted" style={{ left: pos(0) }} />
    </div>
  );
}

const LIFE: Record<string, string> = { BEFORE_ENTRY: "issued, entry not yet open", IN_WINDOW: "in its holding window", EXPIRED: "expired (exit passed)" };
const RANGE_WORDS: Record<string, string> = { AVAILABLE: "verified available", WITHDRAWN: "withdrawn under its contract", UNKNOWN: "verification unavailable: the range is withheld" };
const CLASS_WORDS: Record<string, string> = {
  PROTECTED_PRE_RECEIPT: "sealed until the registered decision",
  UNCLASSIFIABLE: "sealed (record could not be classified)",
  RELEASED_BY_RECEIPT: "released by the confirmation decision",
  AUTHORISED_HISTORICAL: "development rehearsal (historical, exposed data)",
};

function HeadRow({ name, h }: { name: string; h: { origin_session: string; entry_session: string; exit_session: string; lifecycle: string; calendar_basis: string } | null | undefined }) {
  if (!h) return null;
  return (
    <tr className="border-b border-border" data-testid={`head-${name}`} data-lifecycle={h.lifecycle}>
      <th scope="row" className="p-2 font-medium">{name === "ranking" ? "Ranking" : "Return range"}</th>
      <td className="p-2 tabular-nums">{h.origin_session}</td>
      <td className="p-2 tabular-nums">{h.entry_session}</td>
      <td className="p-2 tabular-nums">{h.exit_session}{h.calendar_basis === "EXCHANGE_CALENDAR" ? "" : " (about)"}</td>
      <td className="p-2">{LIFE[h.lifecycle] ?? h.lifecycle}</td>
    </tr>
  );
}

function outcomeCells(h: StockForecastHistory) {
  if (h.outcome_visibility === "SEALED") return [<td key="o" className="p-2 text-muted" data-testid="sealed">{CLASS_WORDS[h.issue_class] ?? "sealed"}</td>, <td key="i" className="p-2 text-muted">—</td>];
  const o = h.outcome;
  const txt = !o || o.state === "NOT_SCORED_YET" ? (h.lifecycle === "EXPIRED" ? "not scored yet" : "window still open") : o.state === "UNRESOLVED" ? `unresolved (${o.unresolved_reason ?? "missing price"})` : pct(o.realised_percent);
  return [<td key="o" className="p-2 tabular-nums">{txt}</td>, <td key="i" className="p-2">{o?.inside_interval90 == null ? "—" : o.inside_interval90 ? "Yes" : "No"}</td>];
}

const REPLAY_WORDS: Record<string, string> = {
  RETAINED_VERIFIED: "Yes: the inputs behind this record are kept and complete",
  RETAINED_INCOMPLETE: "Partly: some kept inputs are missing, so it cannot be rebuilt",
  SNAPSHOT_FAILED: "No: keeping the inputs failed when this record was issued (the record itself is unchanged)",
  PREDATES_RETENTION: "No: issued before inputs were kept (checked only by its data hash, where possible)",
  NO_RECORD: "No record of this origin",
};

export default function StockForecastPanel({ ticker, onOpen }: { ticker: string; onOpen?: (t: string) => void }) {
  const [f, setF] = useState<StockForecast | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setF(null); setErr(null);
    fetchStockForecast(ticker).then(x => live && setF(x)).catch(() => live && setErr("The research forecast could not be loaded."));
    return () => { live = false; };
  }, [ticker]);

  if (err) return <p role="alert" className="text-sm text-bear">{err}</p>;
  if (!f) return <p role="status" className="text-sm text-muted">Loading the research forecast…</p>;
  const d = f.distribution, r = f.ranking, a = f.as_of, ev = f.evidence;
  const onCalendar = a.session_calendar?.basis === "EXCHANGE_CALENDAR";
  return (
    <section id="research-forecast" aria-label={`Research forecast for ${f.ticker}`} data-testid="stock-forecast" data-state={f.state} className="space-y-5 rounded-xl border border-border bg-surface p-5">
      <div>
        <h2 className="text-lg font-semibold">Research forecast for <span className="font-mono">{f.ticker}</span></h2>
        <p role="note" className="mt-1 text-sm font-medium" data-testid="forecast-state">{STATE_TEXT[f.state]}</p>
        {f.reasons.map(x => <p key={x} className="mt-1 text-sm text-muted">{x}</p>)}
      </div>

      {(f.state === "AVAILABLE" || f.state === "EXPIRED") && (
        <>
          <div>
            <h3 className="text-sm font-semibold">When and on what</h3>
            <dl className="mt-2 grid grid-cols-1 gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
              <div className="flex justify-between gap-3"><dt className="text-muted">Based on the close of</dt><dd className="tabular-nums" data-testid="origin">{dayTxt(a.origin_session)}</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">Created</dt><dd className="tabular-nums">{ist(a.forecast_created_utc)}</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">Age of the inputs</dt><dd className="tabular-nums">{a.input_age_days == null ? "—" : `${a.input_age_days} days`}</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">Horizon</dt><dd>{a.horizon_sessions} trading sessions</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">Entry, no earlier than</dt><dd className="tabular-nums">{dayTxt(a.entry_not_before)} (open)</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">{onCalendar ? "Exit, planned" : "Exit, about"}</dt><dd className="tabular-nums" data-testid="exit-date">{dayTxt(a.exit_planned ?? a.exit_about)} (close)</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">Stocks covered</dt><dd className="tabular-nums">{a.distribution_forecasted_count ?? "—"} of {a.eligible_count ?? "—"} eligible</dd></div>
              <div className="flex justify-between gap-3"><dt className="text-muted">Method</dt><dd>{a.method_version}</dd></div>
              {a.replay_status && <div className="flex justify-between gap-3" data-testid="replay-status"><dt className="text-muted">Rebuild from kept inputs</dt><dd className="text-right">{REPLAY_WORDS[a.replay_status.status] ?? a.replay_status.status}</dd></div>}
            </dl>
            {f.heads && (f.heads.ranking || f.heads.distribution) && (
              <div role="region" aria-label="Forecast heads, scroll for more columns" tabIndex={0} className="mt-3 overflow-x-auto rounded border border-border">
                <table className="w-full min-w-[520px] text-left text-sm" data-testid="heads">
                  <caption className="sr-only">Each forecast head with its own origin, entry, exit and state</caption>
                  <thead><tr className="border-b border-border"><th scope="col" className="p-2">Head</th><th scope="col" className="p-2">Origin (close of)</th><th scope="col" className="p-2">Entry (open)</th><th scope="col" className="p-2">Exit (close)</th><th scope="col" className="p-2">State</th></tr></thead>
                  <tbody><HeadRow name="ranking" h={f.heads.ranking} /><HeadRow name="distribution" h={f.heads.distribution} /></tbody>
                </table>
              </div>
            )}
            {f.projection?.range_state && (
              <p className="mt-2 text-xs" data-testid="range-state" data-state={f.projection.range_state.state}>Return range: {RANGE_WORDS[f.projection.range_state.state] ?? f.projection.range_state.state}.</p>
            )}
            {f.feed_freshness && (
              <p className="mt-1 text-xs text-muted" data-testid="feed-freshness">Data feeds (separate from the forecast clocks): {f.feed_freshness.fully_refreshed == null ? "freshness unknown" : f.feed_freshness.fully_refreshed ? "fully refreshed" : `not fully refreshed${f.feed_freshness.stale_optional_inputs?.length ? ` (stale: ${f.feed_freshness.stale_optional_inputs.join(", ")})` : ""}`}{f.feed_freshness.updated_utc ? `, status updated ${ist(f.feed_freshness.updated_utc)}` : ""}.</p>
            )}
            {a.timeline && (
              <div data-testid="timeline" className="mt-3 rounded border border-border p-3 text-xs">
                <p className="font-medium">Five moments, kept apart</p>
                <ol className="mt-1 list-decimal space-y-0.5 pl-5 text-muted">
                  <li>Origin: market close {ist(a.timeline.origin_close_ist)}.</li>
                  <li>Data cutoff: {a.timeline.recorded_in_record ? `prices last fetched ${ist(a.timeline.data_cutoff_utc.prices_last_fetch_utc)}, company filings last fetched ${ist(a.timeline.data_cutoff_utc.filings_last_fetch_utc)}` : "not stored in this older record"}.</li>
                  <li>Candidate frozen: {a.timeline.candidate_frozen_utc ? ist(a.timeline.candidate_frozen_utc) : "not stored in this older record"}{a.timeline.pipeline_amendments_utc.length ? `; later registered pipeline change: ${a.timeline.pipeline_amendments_utc.map(x => `${x.id ?? "?"} (${ist(x.registered_utc)})`).join(", ")}` : ""}.</li>
                  <li>Issued: {ist(a.timeline.issued_ist)}, {a.timeline.issued_hours_before_entry == null ? "—" : a.timeline.issued_hours_before_entry >= 0 ? `${a.timeline.issued_hours_before_entry} hours before the first entry` : `${-a.timeline.issued_hours_before_entry} hours AFTER the first entry`}.</li>
                  <li>First executable entry: {ist(a.timeline.first_entry_open_ist)} (open; {a.timeline.first_entry_open_basis ?? "calendar basis unknown"}).</li>
                </ol>
              </div>
            )}
            <p className="mt-2 text-xs text-muted" data-testid="session-basis">Entry: {a.entry_rule}. Exit: {a.exit_rule}. {onCalendar
              ? `Dates follow the stored NSE trading-holiday calendar${a.session_calendar?.holidays_in_window.length ? ` (exchange holiday in the window: ${a.session_calendar.holidays_in_window.map(dayTxt).join(", ")})` : ""}; an unscheduled closure would move them.`
              : "Dates are weekday estimates: the stored exchange calendar does not cover this window."}</p>
          </div>

          {d ? (
            <div>
              <h3 className="text-sm font-semibold">Likely range of the return over the holding period <span className="font-normal text-muted">(experimental)</span></h3>
              <p className="mt-1 text-sm" data-testid="interval90">90% range: <strong className="tabular-nums">{pct(d.interval90_percent[0])} to {pct(d.interval90_percent[1])}</strong></p>
              <p className="text-sm" data-testid="interval50">50% range: <strong className="tabular-nums">{pct(d.interval50_percent[0])} to {pct(d.interval50_percent[1])}</strong></p>
              <div className="mt-2"><RangeBar q={d.return_percent} base={d.history_baseline_percent} /></div>
              <div role="region" aria-label="Quantile table, scroll for more columns" tabIndex={0} className="mt-3 overflow-x-auto rounded border border-border">
                <table className="w-full min-w-[420px] text-left text-sm">
                  <caption className="sr-only">Return quantiles in percent</caption>
                  <thead><tr className="border-b border-border"><th scope="col" className="p-2">Quantile</th>{d.quantile_levels.map(l => <th key={l} scope="col" className="p-2 tabular-nums">{l}</th>)}</tr></thead>
                  <tbody>
                    <tr className="border-b border-border"><th scope="row" className="p-2 font-medium">Risk-scaled model</th>{d.return_percent.map((x, i) => <td key={i} className="p-2 tabular-nums">{pct(x)}</td>)}</tr>
                    {d.history_baseline_percent && <tr><th scope="row" className="p-2 font-medium">Own history, last 3 years</th>{d.history_baseline_percent.map((x, i) => <td key={i} className="p-2 tabular-nums">{pct(x)}</td>)}</tr>}
                  </tbody>
                </table>
              </div>
              <p className="mt-2 text-xs text-muted">Units: {d.units}. {d.median_note}. Evidence grade of this record: {GRADE[d.evidence_grade ?? ""] ?? d.evidence_grade ?? "unknown"}.</p>
            </div>
          ) : <p className="text-sm text-muted" data-testid="no-distribution">No return range is available for this stock at this origin.</p>}

          {r ? (
            <div>
              <h3 className="text-sm font-semibold">Where this stock ranks <span className="font-normal text-muted">(research only)</span></h3>
              <p className="mt-1 text-sm" data-testid="rank">Combined research rank: <strong className="tabular-nums">{rank(r.combo_pct)}</strong> out of 100 among {r.eligible_count} eligible stocks (100 = ranked best). Frozen technical model: {rank(r.v1_pct)}. Learned models: {rank(r.ensemble_pct)}. Forecast risk rank: {rank(r.risk_pct)} (100 = riskiest).</p>
              <p className="mt-1 text-xs text-muted">{r.meaning}.</p>
            </div>
          ) : <p className="text-sm text-muted">This stock has no research ranking at this origin.</p>}

          {r && (
            <div data-testid="earnings-input">
              <h3 className="text-sm font-semibold">Did company results enter the experimental earnings model for this stock?</h3>
              <p className="mt-1 text-sm">{r.earnings_input.status === "EARNINGS_USED" ? "Yes: at least one as-filed earnings feature was available for this stock at this origin." : `No${r.earnings_input.status ? ` (${r.earnings_input.status.toLowerCase().replace(/_/g, " ")})` : " (status not recorded)"}: ${r.earnings_input.detail ?? "no earnings feature was available"}. Any earnings-augmented score the model produced for this stock rests on price, sector and delivery data only and is not shown as an earnings-based percentile.`}</p>
              {r.earnings_input.aggregate && <p className="mt-1 text-xs text-muted">Across the research ranking, company results were used for {r.earnings_input.aggregate.used} of {r.earnings_input.aggregate.eligible} eligible stocks.</p>}
            </div>
          )}

          {r && (
            <div data-testid="earnings-context">
              <h3 className="text-sm font-semibold">Latest filed quarter <span className="font-normal text-muted">(company results, context only)</span></h3>
              {r.earnings_context ? (
                <>
                  <p className="mt-1 text-sm">Quarter ended {r.earnings_context.period_end ?? "?"}, filed {r.earnings_context.published ?? "?"} ({(r.earnings_context.basis ?? "").toLowerCase()}){r.earnings_context.rev_yoy != null ? `; revenue ${pct(100 * r.earnings_context.rev_yoy, 0)} on the year` : ""}{r.earnings_context.np_yoy != null ? `; profit ${pct(100 * r.earnings_context.np_yoy, 0)} on the year` : ""}{r.earnings_context.margin != null ? `; net margin ${(100 * r.earnings_context.margin).toFixed(Math.abs(r.earnings_context.margin) < 0.1 ? 2 : 1)}%` : ""}{r.earnings_context.loss === 1 ? "; net loss" : ""}.{r.earnings_context.rev_yoy == null && r.earnings_context.np_yoy == null ? " Year-on-year change: unavailable (no filed year-ago quarter in the local store, for example a recent listing)." : ""}</p>
                  <p className="mt-1 text-xs text-muted">{r.earnings_context_age_days != null && r.earnings_context_age_days > 200 ? `Filed ${r.earnings_context_age_days} days before this forecast: older than the 200-day limit, so no earnings feature is used anywhere. ` : r.earnings_context_age_days != null ? `Filed ${r.earnings_context_age_days} days before this forecast. ` : ""}These are as-filed figures shown for context. They are not an input of the range above, and the earnings features did not improve the ranking in the historical test.</p>
                </>
              ) : <p className="mt-1 text-sm text-muted">No filed quarter on record for this stock.</p>}
            </div>
          )}

          {f.history.length > 0 && (
            <div>
              <h3 className="text-sm font-semibold">Earlier forecasts and what happened</h3>
              <p className="mt-1 text-xs text-muted" data-testid="outcome-policy">Outcomes of the registered return-range study are sealed for every stock until its single confirmation decision (not before 14 June 2027); only the forecasts as issued are shown.</p>
              <div role="region" aria-label="Forecast history, scroll for more columns" tabIndex={0} className="mt-2 overflow-x-auto rounded border border-border">
                <table className="w-full min-w-[560px] text-left text-sm" data-testid="history">
                  <caption className="sr-only">Earlier immutable forecasts of this stock; outcomes are shown only where their disclosure is permitted</caption>
                  <thead><tr className="border-b border-border"><th scope="col" className="p-2">Based on close of</th><th scope="col" className="p-2">Recorded</th><th scope="col" className="p-2">90% range</th><th scope="col" className="p-2">Outcome</th><th scope="col" className="p-2">Inside the range?</th></tr></thead>
                  <tbody>{f.history.map(h => (
                    <tr key={h.origin_session} className="border-b border-border" data-visibility={h.outcome_visibility}>
                      <th scope="row" className="p-2 font-medium tabular-nums">{h.origin_session}</th>
                      <td className="p-2 text-xs">{ist(h.written_utc)}<br /><span className="text-muted">{GRADE[h.evidence_grade] ?? h.evidence_grade}</span></td>
                      <td className="p-2 tabular-nums">{h.interval90_percent ? `${pct(h.interval90_percent[0])} to ${pct(h.interval90_percent[1])}` : h.range_withheld ? "withheld" : "—"}</td>
                      {outcomeCells(h)}
                    </tr>))}</tbody>
                </table>
              </div>
            </div>
          )}

          <div>
            <h3 className="text-sm font-semibold">What the evidence says</h3>
            <p role="note" className="mt-1 text-sm font-medium" data-testid="not-validated">{ev.label}</p>
            {[ev.distribution_study, ev.ranking_study].map(s => s && (
              <div key={s.id} className="mt-2 rounded border border-border p-3 text-sm">
                <p className="font-medium">{s.title}: <span data-testid={`study-${s.id}`}>{VERDICT[s.verdict] ?? s.verdict}</span> <span className="font-normal text-muted">(historical test, {s.evidence_grade.toLowerCase().replace(/_/g, " ")})</span></p>
                <ul className="mt-1 list-disc pl-5 text-xs text-muted">{s.headline.map((h, i) => <li key={i}>{h.label}: {h.value}</li>)}</ul>
                {s.note && <p className="mt-1 text-xs text-muted">{s.note}</p>}
              </div>))}
            <p className="mt-2 text-xs text-muted" data-testid="prospective">
              Records written before their entry, so far: ranking journal {ev.prospective.price_journal?.predictions_prospective ?? 0} (distinct dates {ev.prospective.price_journal?.distinct_prospective_origins ?? 0}); return-range journal {ev.prospective.distribution_journal?.predictions_prospective ?? 0} (distinct dates {ev.prospective.distribution_journal?.distinct_prospective_origins ?? 0}; holding windows ended {ev.prospective.distribution_journal?.windows_ended_prospective ?? 0}; performance {ev.prospective.distribution_journal?.performance ?? "sealed"}). Several records on one date are one forecast date, not several.
            </p>
          </div>
          {f.price_data && (
            <div className="rounded border border-border bg-surface p-3" data-testid="price-data-note">
              <h3 className="text-sm font-semibold">Price data behind this stock&apos;s earlier forecasts</h3>
              <p className="mt-1 text-sm">The {f.price_data.records_in_journal} journal records that include this stock were built on the data provider&apos;s uncorrected series, which contains a false one-day fall at {f.price_data.break_session} (a corporate action with ratio {f.price_data.ratio} that the provider applied one session early; verified against the exchange&apos;s own daily bars). The frozen technical score recorded for each origin, and what it would be on the corrected series: {Object.entries(f.price_data.frozen_v1_by_origin).map(([o, v]) => `${o}: ${v.recorded_basis_uncorrected ?? "—"} recorded, ${v.with_corrected_series ?? "—"} corrected`).join("; ")}. Records are immutable and are not edited; forecasts written after the correction state their price-data version.</p>
              <p className="mt-1 text-xs text-muted">{f.price_data.how_to_read}</p>
            </div>
          )}
          {f.replay && <ReplayPanel replay={f.replay} ticker={f.ticker} onOpen={onOpen} />}
          {f.context_event && (
            <div data-testid="context-event">
              <h3 className="text-sm font-semibold">Latest official global policy event <span className="font-normal text-muted">(context only)</span></h3>
              <p className="mt-1 text-sm">{f.context_event.source}: federal funds target {f.context_event.change_bp == null ? "changed" : `${f.context_event.change_bp >= 0 ? "raised" : "cut"} by ${Math.abs(f.context_event.change_bp)} basis points`}{f.context_event.range_low != null && f.context_event.range_high != null ? ` to ${f.context_event.range_low.toFixed(2)}–${f.context_event.range_high.toFixed(2)}%` : ""}, effective {dayTxt(f.context_event.effective_date)}.</p>
              <p className="mt-1 text-xs text-muted">Announced {dayTxt(f.context_event.announcement_date)} ({(f.context_event.announcement_quality ?? "unverified").toLowerCase().replace(/_/g, " ")}); {f.context_event.released_about}. First seen on this machine {ist(f.context_event.first_seen_locally_utc)}. {f.context_event.label}.</p>
            </div>
          )}
          <ul className="list-disc pl-5 text-xs text-muted">{f.not_claims.map(x => <li key={x}>This is {x}.</li>)}</ul>
        </>
      )}
    </section>
  );
}
