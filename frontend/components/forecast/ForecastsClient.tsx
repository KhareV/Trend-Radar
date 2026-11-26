"use client";

import { useEffect, useState } from "react";
import { fetchForecastStatus, fetchForecastUniverse, type EarningsContext, type ForecastStatus, type ForecastUniverse } from "@/lib/v2legacy";
import OperationsPanel from "./OperationsPanel";
import StockForecastPanel from "./StockForecastPanel";

const fmt = (v: number | null | undefined, d = 3) => (typeof v === "number" && Number.isFinite(v) ? v.toFixed(d) : "—");
/** The hindcast section renders only a well-formed summary; anything else drops the section instead of breaking the page. */
function hindcastOk(h: ForecastStatus["hindcast"]): h is NonNullable<ForecastStatus["hindcast"]> {
  return !!h && typeof h === "object" && !!h.overall && typeof h.overall === "object" && !!h.horizons && typeof h.horizons === "object"
    && Object.values(h.horizons).every(x => !!x && Array.isArray(x.models) && x.models.every(m => !!m && typeof m === "object"));
}

const VERDICT_LABEL: Record<string, string> = { NOT_SUPPORTED: "Not supported", PROMISING_UNCONFIRMED: "Promising, unconfirmed", FUTILE: "Futile", NOT_EVALUABLE: "Not evaluable", INCONCLUSIVE: "Inconclusive", MISCALIBRATED: "Miscalibrated", DEVELOPMENT_SUPPORTIVE: "Supportive in development data only" };
const pctTxt = (x: number | null | undefined) => (x == null ? null : `${x >= 0 ? "+" : ""}${(100 * x).toFixed(0)}%`);
function earningsLine(c: EarningsContext | null | undefined): string {
  if (!c) return "no filed quarter on record";
  const parts = [`quarter ended ${c.period_end ?? "?"}, filed ${c.published ?? "?"} (${(c.basis ?? "").toLowerCase()})`];
  if (c.rev_yoy != null) parts.push(`revenue ${pctTxt(c.rev_yoy)} on the year`);
  if (c.np_yoy != null) parts.push(`profit ${pctTxt(c.np_yoy)} on the year`);
  if (c.margin != null) parts.push(`margin ${(100 * c.margin).toFixed(0)}%`);
  if (c.loss === 1) parts.push("net loss");
  return parts.join("; ");
}
const EARN_STATUS_TEXT: Record<string, string> = { EARNINGS_USED: "earnings used", NO_FILING_IN_STORE: "no filing stored for this security", NO_USABLE_FILING: "filings stored but none usable (template or unit problem)", NO_COMPARABLE_TOP_LINE: "readable filing without a top line comparable across quarters (for example an insurer)", RECONCILIATION_MISMATCH: "latest quarter does not reconcile with its year-to-date figures; left missing", EXPIRED: "latest filing older than 200 days", NO_FEATURE_COMPUTED: "no feature computed" };
const FRESH_LABEL: Record<string, string> = { prices: "Stock prices (scan)", history: "Research price history", mto: "NSE delivery data", announcements: "NSE company announcements", earnings: "As-filed company results", journal: "Prospective journal" };
const FRESH_STATE: Record<string, string> = { OK: "up to date", STALE: "out of date", FAILED: "failed", SKIPPED: "skipped", UNKNOWN: "never synchronised" };

/** Find any stock in the current research ranking by NSE symbol and open its forecast detail (ranking, return range, dates, evidence). */
function StockLookup() {
  const [uni, setUni] = useState<ForecastUniverse | "unavailable" | null>(null);
  const [text, setText] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  useEffect(() => { let live = true; fetchForecastUniverse().then(x => live && setUni(x)).catch(() => live && setUni("unavailable")); return () => { live = false; }; }, []);
  const submit = (e: React.FormEvent) => { e.preventDefault(); const t = text.trim().toUpperCase(); if (t) setChosen(t); };
  return (
    <section aria-label="Look up a stock" className="space-y-3">
      <h2 className="text-lg font-semibold">Look up a stock</h2>
      <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1">
          <label htmlFor="stock-lookup" className="text-sm font-medium">NSE symbol</label>
          <input id="stock-lookup" list="stock-lookup-list" value={text} onChange={e => setText(e.target.value)} autoComplete="off" spellCheck={false} placeholder="for example RELIANCE" className="w-64 rounded border border-border bg-surface-2 px-3 py-1.5 font-mono text-sm" />
          {uni && uni !== "unavailable" && <datalist id="stock-lookup-list">{uni.rows.map(r => <option key={r.ticker} value={r.ticker.replace(/\.NS$/, "")} />)}</datalist>}
        </div>
        <button type="submit" className="rounded-md border border-border bg-surface-2 px-3 py-1.5 text-sm hover:text-text">Show forecast</button>
      </form>
      <p className="text-xs text-muted">{uni === "unavailable" || (uni && uni.eligible_count === 0) ? "No research ranking is available on this machine yet (run ./trendradar refresh); a lookup still reports what is missing." : uni ? `${uni.eligible_count} stocks are in the current research ranking (based on the close of ${uni.origin_session ?? "?"}).` : "Loading the list of stocks…"}</p>
      {chosen && <StockForecastPanel ticker={chosen} onOpen={t => { setText(t.replace(/\.NS$/, "")); setChosen(t); }} />}
    </section>
  );
}

export default function ForecastsClient() {
  const [s, setS] = useState<ForecastStatus | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => { let live = true; fetchForecastStatus().then(x => live && setS(x)).catch(() => live && setErr(true)); return () => { live = false; }; }, []);
  if (err) return <p role="alert" className="text-sm text-bear">Forecast status could not be loaded.</p>;
  if (!s) return <p className="text-sm text-muted">Loading…</p>;
  return (
    <div className="space-y-8">
      <section aria-label="Summary" className="rounded-xl border border-border bg-surface p-5">
        <p className="text-base">No forecast is available yet, and none is invented. A forecast appears here only when a model has been estimated on enough real history and its evaluation status can be shown.</p>
        <p className="mt-2 text-sm text-muted">Your technical score is a ranking of past price behaviour (the frozen ten-factor model). It is the benchmark any future forecast must beat; it is not a forecast.</p>
      </section>

      <StockLookup />

      {s.freshness && (
        <section aria-label="Data freshness" className="space-y-3">
          <h2 className="text-lg font-semibold">How fresh is the data behind this page?</h2>
          {!s.freshness.research_ranking_fresh && (
            <p role="note" className="rounded border border-border bg-surface p-3 text-sm font-medium">The research ranking below is <strong>not fully refreshed</strong>: at least one required input is out of date, failed or has never been synchronised. Treat it as stale. {!s.freshness.default_ranking_fresh ? "The stock scan itself is also not confirmed fresh." : ""}</p>
          )}
          {s.freshness.stale_optional_inputs.length > 0 && (
            <p className="text-xs text-muted">Optional research inputs not up to date: {s.freshness.stale_optional_inputs.map(k => FRESH_LABEL[k] ?? k).join(", ")}. The default ranking does not use them.</p>
          )}
          <div role="region" aria-label="Freshness table, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border">
            <table className="w-full min-w-[520px] text-left text-sm">
              <caption className="sr-only">Status of each input to the forecast</caption>
              <thead><tr className="border-b border-border"><th scope="col" className="p-3">Input</th><th scope="col" className="p-3">Status</th><th scope="col" className="p-3">Latest</th><th scope="col" className="p-3">Note</th></tr></thead>
              <tbody>{Object.entries(s.freshness.steps).map(([k, v]) => (
                <tr key={k} className="border-b border-border">
                  <th scope="row" className="p-3 font-medium">{FRESH_LABEL[k] ?? k}</th>
                  <td className="p-3">{FRESH_STATE[v.status] ?? "unknown"}</td>
                  <td className="p-3 tabular-nums">{v.last_event_time ? v.last_event_time.slice(0, 10) : "—"}</td>
                  <td className="p-3 text-xs text-muted">{v.error ?? v.version ?? ""}</td>
                </tr>))}</tbody>
            </table>
          </div>
          <p className="text-xs text-muted">Synchronised {s.freshness.updated_utc ? s.freshness.updated_utc.slice(0, 16).replace("T", " ") + " UTC" : "never"}. Updated by ./trendradar refresh; nothing runs in the background.</p>
        </section>
      )}

      <section aria-label="Horizons" className="space-y-3">
        <h2 className="text-lg font-semibold">What would be forecast</h2>
        <div role="region" aria-label="Horizons table, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border">
          <table className="w-full min-w-[640px] text-left text-sm">
            <caption className="sr-only">Forecast horizons and their status</caption>
            <thead><tr className="border-b border-border"><th scope="col" className="p-3">Horizon</th><th scope="col" className="p-3">Target</th><th scope="col" className="p-3">Status</th><th scope="col" className="p-3">History</th></tr></thead>
            <tbody>{s.horizons.map(h => (
              <tr key={h.id} className="border-b border-border align-top">
                <th scope="row" className="p-3 font-medium">{h.sessions} sessions</th>
                <td className="p-3 text-muted">{h.definition}</td>
                <td className="p-3"><span className="font-medium">No valid forecast</span><br /><span className="text-xs text-muted">{h.reasons.join(" ")}</span></td>
                <td className="p-3 tabular-nums">{h.history_sessions} of {h.required_sessions} sessions needed</td>
              </tr>))}</tbody>
          </table>
        </div>
        <p className="text-xs text-muted">Decision at the close, execution at the next open. Relative outcomes subtract the universe average over the same window. {s.price_basis}.</p>
      </section>

      {hindcastOk(s.hindcast) && (
        <section aria-label="Hindcast on real history" className="space-y-3">
          <h2 className="text-lg font-semibold">Hindcast on the saved real history (research only, not a forecast)</h2>
          <p role="note" className="rounded border border-border bg-surface p-3 text-sm font-medium">No skill is claimed. Nothing on this table may be read as a forecast, a probability or advice.</p>
          <p className="text-sm">{s.hindcast.overall.track_a === "NO_VALID_FORECAST" ? "No valid forecast." : (s.hindcast.overall.track_a ?? "")} {s.hindcast.overall.reason ?? ""}</p>
          <p className="text-xs text-muted">Evidence grade {s.hindcast.evidence_grade}; universe {s.hindcast.universe}; {s.hindcast.sessions} sessions, {s.hindcast.first_session} to {s.hindcast.last_session}; locked test: {s.hindcast.locked_test}. Benchmark: {s.hindcast.benchmark}. {s.hindcast.family_size} rank-IC tests were run in total (the two controls that contain no information included); only those tests are covered by the adjustment. Where there are too few independent blocks the p-values are not shown, because the usual formulas are over-confident there.</p>
          {Object.entries(s.hindcast.horizons).map(([hid, h]) => (
            <div key={hid} role="region" aria-label={`Hindcast ${hid}, scroll for more columns`} tabIndex={0} className="overflow-x-auto rounded border border-border">
              <table className="w-full min-w-[560px] text-left text-sm">
                <caption className="p-3 text-left text-xs text-muted">{hid}: {(h.state ?? "").replaceAll("_", " ").toLowerCase()}. {h.origins} weekly origins, about {h.effective_blocks ?? 0} independent blocks. {h.reason ?? ""}</caption>
                <thead><tr className="border-b border-border"><th scope="col" className="p-3">Method</th><th scope="col" className="p-3">Mean rank IC</th><th scope="col" className="p-3">p, non-overlapping origins</th><th scope="col" className="p-3">p, adjusted for all tests</th></tr></thead>
                <tbody>{h.models.map(m => { const few = (h.effective_blocks ?? 0) < 6; return (<tr key={m.model} className="border-b border-border"><th scope="row" className="p-3 font-medium">{(m.model ?? "").replaceAll("_", " ")}</th><td className="p-3 tabular-nums">{fmt(m.mean_rank_ic)}</td><td className="p-3 tabular-nums">{fmt(m.p_thinned_median, 2)}</td><td className="p-3 tabular-nums">{few ? "not reliable (too few blocks)" : fmt(m.holm_p, 3)}</td></tr>); })}</tbody>
              </table>
            </div>
          ))}
          <p className="text-xs text-muted">The single-stock up/down probability was also tested (Track B) and is not shown: it did not beat simply using the base rate, and the base rate itself moved from the training period to the test period. Economics: {s.hindcast.economics.note ?? "not evaluated"}.</p>
        </section>
      )}

      {s.long_study && s.long_study.stages?.locked?.horizons?.H20 && (
        <section aria-label="Long-history study" className="space-y-3">
          <h2 className="text-lg font-semibold">Long-history study (2007 onward, research only)</h2>
          <p role="note" className="rounded border border-border bg-surface p-3 text-sm">Learned ranking models were fitted on about 11 years of history, their settings chosen on 2019–2022, frozen, and tested once on 2023–September 2025. Their ranking signal in that test is small, <strong>is not clearly better than the existing technical score</strong> (every candidate failed a pre-registered clause, so the technical score stays the default), and is <strong>not trustworthy as skill</strong>: the universe holds only today&apos;s surviving stocks, about half of the signal disappears when a single liquidity feature (a typical survivorship signature) is removed{s.long_study.posthoc?.ridge_ic_without_liquidity_feature != null ? ` (${fmt(s.long_study.posthoc.ridge_ic_all_features, 3)} to ${fmt(s.long_study.posthoc.ridge_ic_without_liquidity_feature, 3)})` : ""}, and it fades through 2025. Portfolio comparisons are not shown: the equal-weight portfolio of the same surviving stocks returned far more than the market index over the same periods{s.long_study.posthoc?.ew_survivor_universe_gross != null ? ` (${fmt(100 * s.long_study.posthoc.ew_survivor_universe_gross, 0)}% against ${fmt(100 * (s.long_study.posthoc.nsei_price_index_same_periods ?? 0), 0)}% for the price index)` : ""}, which is what survivorship does.</p>
          <div role="region" aria-label="Locked test, 20 sessions, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border">
            <table className="w-full min-w-[620px] text-left text-sm">
              <caption className="p-3 text-left text-xs text-muted">Locked test at 20 sessions: {s.long_study.stages.locked.horizons.H20.origins} weekly origins, {s.long_study.stages.locked.horizons.H20.first} to {s.long_study.stages.locked.horizons.H20.last}. RankIC is the average correlation between the ranking and what stocks later did, near 0 for a useless ranking; p-values are the conservative ones (not adjusted for the number of methods tried).</caption>
              <thead><tr className="border-b border-border"><th scope="col" className="p-3">Method</th><th scope="col" className="p-3">Mean rank IC</th><th scope="col" className="p-3">p (conservative)</th><th scope="col" className="p-3">Uplift over technical score</th><th scope="col" className="p-3">Verdict</th></tr></thead>
              <tbody>{s.long_study.stages.locked.horizons.H20.models.map(m => { const v = s.long_study!.verdicts?.[m.model ?? ""]; return (<tr key={m.model ?? "?"} className="border-b border-border"><th scope="row" className="p-3 font-medium">{(m.model ?? "").replaceAll("_", " ")}</th><td className="p-3 tabular-nums">{fmt(m.mean_ic, 4)}</td><td className="p-3 tabular-nums">{fmt(m.p_conservative, 3)}</td><td className="p-3 tabular-nums">{m.uplift_vs_v1 == null ? "—" : `${fmt(m.uplift_vs_v1, 4)} (p ${fmt(m.uplift_p, 2)})`}</td><td className="p-3">{v?.verdict ? v.verdict.replaceAll("_", " ").toLowerCase() : "—"}</td></tr>); })}</tbody>
            </table>
          </div>
          <p className="text-xs text-muted">Single-stock up/down probabilities were tested too and are not shown: on the locked period they did no better than the base rate{s.long_study.stages.locked.track_b?.calibration_slope != null ? ` (calibration slope ${fmt(s.long_study.stages.locked.track_b.calibration_slope, 2)}, where 1 would be well calibrated)` : ""}. The most recent year, which had already been looked at, is reported separately and is not confirmation.</p>
        </section>
      )}

      {s.long_study?.extension?.long_walk_forward && Object.keys(s.long_study.extension.long_walk_forward).length > 0 && (
        <section aria-label="Extension study" className="space-y-3">
          <h2 className="text-lg font-semibold">Longer record, liquid universes and pretrained models (research only)</h2>
          <p role="note" className="rounded border border-border bg-surface p-3 text-sm">Over a 13-year walk-forward record ({s.long_study.extension.first} to {s.long_study.extension.last}) the existing technical score shows a positive ranking signal in this record (not statistically significant among the 150 most liquid stocks), and the learned ensemble adds a little on top. Most of that addition falls before 2023 or in the 2019–2022 window used to choose its settings; after the settings were frozen (2023–September 2025) the gain is about the same size across all stocks but close to zero among the 250 most liquid. It roughly halves when one liquidity feature is removed and does not survive the correction for how many things were tested, so every candidate is classed as not supported. The universe holds only today&apos;s surviving stocks and its size changes over the years, so the universe comparison is suggestive, not proof. This is not &ldquo;highly accurate&rdquo;: a ranking correlation of about 0.05 is a small edge.</p>
          <div role="region" aria-label="Long walk-forward by universe, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border">
            <table className="w-full min-w-[620px] text-left text-sm">
              <caption className="p-3 text-left text-xs text-muted">Average rank correlation with what stocks later did (20 sessions). Universes: all surviving stocks, or the 250 / 150 most liquid at each date.</caption>
              <thead><tr className="border-b border-border"><th scope="col" className="p-3">Universe</th><th scope="col" className="p-3">Technical score</th><th scope="col" className="p-3">Learned ensemble</th><th scope="col" className="p-3">Gain (p)</th><th scope="col" className="p-3">Gain after settings were frozen (2023–25)</th><th scope="col" className="p-3">Ensemble without liquidity feature</th></tr></thead>
              <tbody>{Object.entries(s.long_study.extension.long_walk_forward).map(([k, v]) => (<tr key={k} className="border-b border-border"><th scope="row" className="p-3 font-medium">{k.replace("_trained", "").replace("PIT", "Top ").replace("ALL", "All stocks")}</th><td className="p-3 tabular-nums">{fmt(v.v1_ic, 3)}</td><td className="p-3 tabular-nums">{fmt(v.ensemble_ic, 3)}</td><td className="p-3 tabular-nums">{fmt(v.uplift, 3)} (p {fmt(v.uplift_p, 2)})</td><td className="p-3 tabular-nums">{fmt(v.uplift_post, 3)}</td><td className="p-3 tabular-nums">{fmt(v.ensemble_ic_without_liquidity, 3)}</td></tr>))}</tbody>
            </table>
          </div>
          {s.long_study.extension.pretrained?.locked && (
            <div role="region" aria-label="Pretrained models, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border">
              <table className="w-full min-w-[420px] text-left text-sm">
                <caption className="p-3 text-left text-xs text-muted">Pretrained forecasting models used as they come (no training on this data), top-250 liquid stocks, 2023 to September 2025 (36 dates: too few to detect a small edge either way). These models post-date the period, so this is a retrospective check, and none showed a detectable advantage over the technical score.</caption>
                <thead><tr className="border-b border-border"><th scope="col" className="p-3">Model</th><th scope="col" className="p-3">Mean rank correlation</th><th scope="col" className="p-3">p</th></tr></thead>
                <tbody>{Object.entries(s.long_study.extension.pretrained.locked).map(([k, v]) => (<tr key={k} className="border-b border-border"><th scope="row" className="p-3 font-medium">{k.replaceAll("_", " ")}</th><td className="p-3 tabular-nums">{fmt(v.ic, 3)}</td><td className="p-3 tabular-nums">{fmt(v.p, 2)}</td></tr>))}</tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {s.long_study?.extension?.studies?.verdicts && Object.keys(s.long_study.extension.studies.verdicts).length > 0 && (
        <section aria-label="Neural, sector and delivery studies" className="space-y-3">
          <h2 className="text-lg font-semibold">Neural models, sector, delivery and announcement studies (research only)</h2>
          <p role="note" className="rounded border border-border bg-surface p-3 text-sm">Locally re-implemented neural models (StockMixer-style, MASTER-style, GRU, and a masked-reconstruction variant), sector-relative features, official NSE delivery-percentage data, rule-tagged NSE company announcements (results, ratings, management changes, orders, negative-news words; no AI reads any text) and a final equal-weight combination were each tested against the existing technical score with rules fixed in advance. <strong>None met its rule</strong>: the neural models rank no better than the technical score, and the extra features raise the average ranking correlation a little (about 0.058 to 0.069 across all stocks) without surviving the correction for the {s.long_study.extension.studies.family_size ?? "many"} comparisons made. Announcement types showed no effect beyond the general drift of surviving stocks, and negative-news announcements were not followed by more big falls than usual, so no news risk flag is offered. The blend of the learned ensemble with the technical score is the best equal-weight mix tried, but its gain after 2023 is small and not significant. This is not a validated forecast and not &ldquo;highly accurate&rdquo;; the live research ranking is the only part that will be checked on future prices.</p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[420px] text-sm">
              <caption className="p-3 text-left text-xs text-muted">Pre-registered verdicts for {Object.keys(s.long_study.extension.studies.verdicts).length} candidate groups; {s.long_study.extension.studies.tests_completed ?? "—"} tests completed.</caption>
              <thead><tr className="border-b border-border text-left"><th scope="col" className="p-3">Candidate</th><th scope="col" className="p-3">Verdict</th></tr></thead>
              <tbody>{Object.entries(s.long_study.extension.studies.verdicts).map(([k, v]) => (<tr key={k} className="border-b border-border"><th scope="row" className="p-3 font-medium">{k.replace(":", " · ").replaceAll("_", " ")}</th><td className="p-3">{v.verdict ? v.verdict.replaceAll("_", " ").toLowerCase() : "—"}</td></tr>))}</tbody>
            </table>
          </div>
        </section>
      )}

      {s.research_ranking && Array.isArray(s.research_ranking.rows) && (
        <section aria-label="Research ranking" className="space-y-3">
          <h2 className="text-lg font-semibold">Current research ranking (not a forecast)</h2>
          <p role="note" className="rounded border border-border bg-surface p-3 text-sm font-medium">Research only. This ranks stocks against each other as of {s.research_ranking.origin_session}; it is not a price target, not the chance a stock will rise, and not advice. Its record against the technical score is unproven (see above).</p>
          {s.research_ranking.earnings_input && <p className="text-xs text-muted" data-testid="earnings-coverage">Company results were used for {s.research_ranking.earnings_input.used} of {s.research_ranking.earnings_input.eligible} eligible stocks ({s.research_ranking.earnings_input.eligible ? Math.round(100 * s.research_ranking.earnings_input.used / s.research_ranking.earnings_input.eligible) : 0}%). For the others the earnings-augmented model has no earnings input, so no earnings-based percentile is shown (a dash).</p>}
          <p className="text-xs text-muted">{s.research_ranking.meaning} {s.research_ranking.eligible_count} eligible stocks. Agreement with the technical score: rank correlation {fmt(s.research_ranking.rank_correlation_with_v1, 2)}.</p>
          <div role="region" aria-label="Top of the research ranking, scroll for more columns" tabIndex={0} className="relative overflow-x-auto rounded border border-border">
            <table className="w-full min-w-[900px] text-left text-sm">
              <caption className="sr-only">Highest-ranked stocks by the combined research rank (equal-weight average of the learned ensemble and the technical score)</caption>
              <thead><tr className="border-b border-border"><th scope="col" className="p-3">Stock</th><th scope="col" className="p-3">Combined research rank percentile</th><th scope="col" className="p-3">Learned-ensemble percentile</th><th scope="col" className="p-3">Technical score percentile</th><th scope="col" className="p-3">Methods in their top fifth</th><th scope="col" className="p-3">Risk percentile (experimental)</th><th scope="col" className="p-3">Earnings-augmented percentile (experimental)</th><th scope="col" className="p-3">Latest filed quarter (context only)</th></tr></thead>
              <tbody>{s.research_ranking.rows.slice(0, 20).map((r, i) => (<tr key={`${r.ticker ?? "?"}-${i}`} className="border-b border-border"><th scope="row" className="p-3 font-medium">{(r.ticker ?? "").replace(".NS", "")}</th><td className="p-3 tabular-nums">{fmt(r.combo_pct ?? null, 1)}</td><td className="p-3 tabular-nums">{fmt(r.ensemble_pct, 1)}</td><td className="p-3 tabular-nums">{fmt(r.v1_pct, 1)}</td><td className="p-3 tabular-nums">{r.models_agreeing_top_quintile} of 3</td><td className="p-3 tabular-nums">{fmt(r.risk_pct ?? null, 0)}</td><td className="p-3 tabular-nums">{r.earn_pct != null ? fmt(r.earn_pct, 0) : <span title={EARN_STATUS_TEXT[r.earn_status ?? ""] ?? "no earnings input"}>—<span className="sr-only"> {EARN_STATUS_TEXT[r.earn_status ?? ""] ?? "no earnings information was used"}</span></span>}</td><td className="p-3 text-xs">{earningsLine(r.earnings_context)}</td></tr>))}</tbody>
            </table>
          </div>
        </section>
      )}

      {s.risk_shadow && (
        <section aria-label="Experimental risk forecast" className="space-y-2">
          <h2 className="text-lg font-semibold">Experimental risk forecast (research only, not validated)</h2>
          <p role="note" className="rounded border border-border bg-surface p-3 text-sm">Besides the ranking, a fixed model estimates how large the day-to-day swings of each stock are likely to be over the next 20 sessions (a risk measure, not a return forecast). In the 14-year record of surviving stocks it estimated this much better than the standard simple methods, and in every period, but it did <strong>not</strong> pass the strict pre-registered rule against the standard regression benchmark among the 250 most liquid stocks (p-value 0.11 after correcting for the {s.long_study?.extension?.studies?.family_size ?? "many"} comparisons made), so it is classed as <strong>not supported</strong>. It is therefore only recorded for the future and shown as a percentile (100 = highest estimated risk). It is not validated.</p>
          <p className="text-sm">Recorded forecasts: {s.risk_shadow.predictions} ({s.risk_shadow.predictions_prospective} written before their outcome could exist). Scored so far: {s.risk_shadow.outcomes_prospective}; origins fully scored: {s.risk_shadow.matured_origins_prospective}.{s.risk_shadow.ridge_vs_har ? ` Average advantage over the standard regression benchmark on those origins: ${fmt(s.risk_shadow.ridge_vs_har.mean_qlike_advantage, 4)} (error units, over ${s.risk_shadow.ridge_vs_har.n} origins; positive means better).` : " No outcome has matured yet; the first can after 20 more trading sessions."}</p>
        </section>
      )}

      {s.earnings_candidate && (
        <section aria-label="Experimental earnings candidate" className="space-y-2">
          <h2 className="text-lg font-semibold">Experimental earnings-augmented ranking (research only, not validated)</h2>
          <p role="note" className="rounded border border-border bg-surface p-3 text-sm">A separate candidate ({s.earnings_candidate.candidate_version}) adds eight figures taken from each company&apos;s own filed quarterly results (growth, change in growth, profit margin, loss indicator and a comparison with the company&apos;s own earlier changes) to the same inputs as the ranking above. The comparison with its own history is a statistical stand-in, <strong>not</strong> a surprise against analyst or market expectations, which are not available. Its saved history is exploratory (see the context studies below) and it is recorded for the future under its own version, so earlier records cannot count for it.</p>
          <p className="text-sm">Recorded journal entries: {s.earnings_candidate.predictions} ({s.earnings_candidate.predictions_prospective} written before their outcome could exist), latest origin {s.earnings_candidate.latest_origin ?? "none"}; share of eligible stocks with filed figures at that origin: {s.earnings_candidate.latest_matched_share == null ? "unknown" : `${fmt(100 * s.earnings_candidate.latest_matched_share, 0)}%`}. Origins fully scored: {s.earnings_candidate.matured_ensemble_origins}{s.earnings_candidate.matured_ensemble_mean_rank_ic == null ? "; no outcome has matured yet." : `; average rank correlation on those origins: ${fmt(s.earnings_candidate.matured_ensemble_mean_rank_ic, 3)}.`}</p>
        </section>
      )}

      {s.context_studies && s.context_studies.rows.length > 0 && (
        <section aria-label="Context studies" className="space-y-3">
          <h2 className="text-lg font-semibold">Context studies: announcements, scheduled news and filed results (historical, exploratory)</h2>
          <p role="note" className="rounded border border-border bg-surface p-3 text-sm">{s.context_studies.separation_note}</p>
          <ul className="space-y-3">
            {s.context_studies.rows.map((c, i) => (
              <li key={`${c.id ?? "study"}-${i}`} className="rounded border border-border p-3 space-y-1">
                <p className="text-sm font-medium">{c.title} <span className="ml-1 rounded border border-border px-1.5 py-0.5 text-xs">{VERDICT_LABEL[c.verdict ?? ""] ?? c.verdict}</span> <span className="ml-1 text-xs text-muted">{c.evidence_grade}</span></p>
                <p className="text-xs text-muted">Studied target: {c.target}</p>
                <ul className="list-disc pl-5 text-sm">{c.headline.map((h, j) => (<li key={j}><span className="text-muted">{h.label}:</span> {h.value}</li>))}</ul>
                {c.note && <p className="text-xs text-muted">{c.note}</p>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {s.shadow && (
        <section aria-label="Prospective journal" className="space-y-2">
          <h2 className="text-lg font-semibold">Prospective journal</h2>
          <p className="text-sm">Predictions are written to a tamper-evident journal before the outcome exists and scored after it matures: {s.shadow.predictions_prospective} strictly prospective predictions written and {s.shadow.outcomes_prospective} scored so far ({s.shadow.predictions - s.shadow.predictions_prospective} earlier test entries are not counted, because their starting price was already known). Matured results are the only evidence here that is truly out of sample; until enough exist, nothing above is a validated forecast.</p>
        </section>
      )}

      <OperationsPanel />

      <section aria-label="Exploratory evaluation" className="space-y-3">
        <h2 className="text-lg font-semibold">What the saved history shows (exploratory, not evidence of skill)</h2>
        <p className="text-sm text-muted">Plain price momentum, checked against what actually happened next. The history holds {s.history.aligned_sessions} real trading sessions ({s.history.first_session} to {s.history.last_session}) for {s.history.securities} stocks; the checks start once enough earlier history exists, so each row below states its own dates. {s.comparisons ? `This is ${s.comparisons.count} comparisons, ${s.comparisons.adjustment}.` : ""} Rank IC near 0 means the signal did not rank future winners ahead of losers.</p>
        <div role="region" aria-label="Exploratory evaluation table, scroll for more columns" tabIndex={0} className="overflow-x-auto rounded border border-border">
          <table className="w-full min-w-[640px] text-left text-sm">
            <caption className="sr-only">Exploratory evaluation of simple momentum signals</caption>
            <thead><tr className="border-b border-border"><th scope="col" className="p-3">Signal</th><th scope="col" className="p-3">Horizon</th><th scope="col" className="p-3 text-right">Dates</th><th scope="col" className="p-3 text-right">Rank IC</th><th scope="col" className="p-3 text-right">t-stat</th><th scope="col" className="p-3 text-right">Top − bottom fifth</th></tr></thead>
            <tbody>{s.exploratory.map((e, i) => (
              <tr key={i} className="border-b border-border"><th scope="row" className="p-3 font-mono font-normal">{e.signal}</th><td className="p-3">{e.horizon}</td><td className="p-3 text-right tabular-nums">{e.dates ?? "—"}{e.first_decision_session ? <span className="block text-xs text-muted">{e.first_decision_session} to {e.last_decision_session}</span> : null}</td>
                <td className="p-3 text-right tabular-nums">{fmt(e.mean_rank_ic)}</td><td className="p-3 text-right tabular-nums">{fmt(e.ic_t_stat, 2)}</td><td className="p-3 text-right tabular-nums">{e.top_minus_bottom == null ? "—" : `${(e.top_minus_bottom * 100).toFixed(2)}%`}</td></tr>))}</tbody>
          </table>
        </div>
        <dl className="grid gap-1 text-xs text-muted sm:grid-cols-[auto,1fr] sm:gap-x-3">
          <dt className="font-medium text-text-dim">Rank IC</dt><dd>How well the signal ranked stocks against what happened next: 0 means no relationship, 1 would be perfect.</dd>
          <dt className="font-medium text-text-dim">t-stat</dt><dd>How far that result is from pure chance. With only a handful of dates the bar is high: about 2.4 with 8 dates, 2.6 with 6. Below that, it cannot be told apart from luck.</dd>
          <dt className="font-medium text-text-dim">Top − bottom fifth</dt><dd>The average difference in relative return between the fifth of stocks the signal ranked highest and the fifth it ranked lowest.</dd>
          <dt className="font-medium text-text-dim">Dates</dt><dd>How many separate, non-overlapping checks the figures are based on. Few dates means little confidence.</dd>
        </dl>
        <ul className="list-disc pl-5 text-xs text-muted">{[...new Set(s.exploratory.flatMap(e => e.caveats ?? []).map(c => c.replace(/^\d+ non-overlapping dates/, "Each row uses only its own non-overlapping dates")))].map(c => <li key={c}>{c}</li>)}</ul>
      </section>

      <section aria-label="Benchmark" className="space-y-2">
        <h2 className="text-lg font-semibold">The benchmark: your technical score</h2>
        <p className="text-sm">{s.baseline.model}: {s.baseline.meaning}.</p>
        <p className="text-sm text-muted">It cannot be evaluated historically yet: {s.baseline.why}.</p>
      </section>

      <section aria-label="What is needed" className="space-y-2">
        <h2 className="text-lg font-semibold">What is needed for a real forecast</h2>
        <ul className="list-disc pl-5 text-sm">{s.data_requirements.map(r => <li key={r}>{r}</li>)}</ul>
        <p className="text-sm text-muted">Recording forward predictions is off: {s.prediction_log.note}. Genuine forward records so far: {s.prediction_log.genuine_forward_records}. No trades are made and nothing is sent anywhere.</p>
      </section>
    </div>
  );
}
