"use client";
import { useState } from "react";
import type { Block, Json, Study } from "@/lib/candidates/api";
import { Chart } from "../lab/Charts";
import { BlockHeader, Facts, Table, asNum, fx, isBlock, pct, textOf, words } from "./ui";

const blk = (v: Json | undefined): Block => (isBlock(v) ? v : {});
function Honest({ b, title, diag }: { b: Block; title: string; diag: Block }) {
  // A block that was not computed is reported as such; it is never replaced by a placeholder number.
  const state = b?.state;
  return <div className="space-y-1 rounded border border-border p-3" data-testid={`diag-${title.toLowerCase().replaceAll(" ", "-")}`}>
    <BlockHeader title={title} state={state ?? "UNAVAILABLE"} reason={b?.reason} window={diag.observation_window} cutoff={diag.available_at_cutoff} />
    <p className="text-sm">{state === "NOT_REQUESTED" ? "NOT_REQUESTED: this block was not part of the preregistered specification." : "UNAVAILABLE: this block could not be computed. Nothing is substituted."}</p></div>;
}
const ok = (b: Block): boolean => b.state === "AVAILABLE";

function Correlation({ diag, names }: { diag: Block; names: string[] }) {
  const b = blk(diag.factor_correlation), red = blk(diag.redundancy);
  if (!ok(b)) return <Honest b={b} title="Factor correlation" diag={diag} />;
  const pooled = blk(b.pooled_spearman) ?? {}, byDate = blk(b.by_date) ?? {};
  const get = (a: string, c: string): number | null => asNum(pooled[`${a}|${c}`]) ?? asNum(pooled[`${c}|${a}`]);
  const pairs = Object.keys(pooled);
  const factors = names.length ? names : [...new Set(pairs.flatMap(p => p.split("|")))];
  return <div className="space-y-3 rounded border border-border p-3" data-testid="diag-factor-correlation">
    <BlockHeader title="Factor correlation (pooled Spearman, descriptive)" state={b.state} window={diag.observation_window} cutoff={diag.available_at_cutoff} />
    <Table label="Pooled Spearman correlation matrix" head={["Factor", ...factors]} min={Math.max(420, 110 * (factors.length + 1))} rows={factors.map(a => [a, ...factors.map(c => (a === c ? "1.0000" : fx(get(a, c))))])} />
    <Chart title="Absolute pooled correlation by factor pair" summary="Bar chart of the absolute pooled Spearman correlation for every factor pair; the matrix above holds the same numbers." labels={pairs} series={[{ name: "Absolute pooled Spearman", values: pairs.map(p => { const n = asNum(pooled[p]); return n === null ? null : Math.abs(n); }) }]} bars fmt={v => v.toFixed(3)} />
    <details><summary className="min-h-11 cursor-pointer py-2 text-sm">Mean per-date correlation and rolling windows</summary>
      <Table label="Per-date correlation" head={["Pair", "Mean", "Dates", "Rolling means"]} rows={Object.entries(byDate).map(([k, v]) => { const r = blk(v) ?? {}; return [k, fx(r.mean), textOf(r.n_dates), Array.isArray(r.rolling) ? r.rolling.map(x => fx(x, 3)).join(", ") : "not available"]; })} /></details>
    {red.state === "AVAILABLE" && <div className="space-y-1 text-sm" data-testid="diag-redundancy"><h5 className="font-medium">Redundancy recommendation</h5>
      <p>Threshold: absolute Spearman at or above {fx(red.threshold, 2)}. Applied automatically: {red.applied_automatically === true ? "Yes" : "No — a recommendation only; the specification is never changed."}</p>
      {Array.isArray(red.recommendation) && red.recommendation.length ? <Facts value={red.recommendation} label="Redundancy recommendation" /> : <p>No factor pair reaches the redundancy threshold.</p>}</div>}
  </div>;
}
function Missingness({ diag }: { diag: Block }) {
  const b = blk(diag.missingness);
  if (!ok(b)) return <Honest b={b} title="Missingness by sector" diag={diag} />;
  const f = blk(b.factors) ?? {}, sectors = [...new Set(Object.values(f).flatMap(x => Object.keys(blk(blk(x)?.by_sector) ?? {})))].sort();
  return <div className="space-y-2 rounded border border-border p-3" data-testid="diag-missingness-by-sector">
    <BlockHeader title="Missingness by sector" state={b.state} window={diag.observation_window} cutoff={diag.available_at_cutoff} />
    <Table label="Missing-value rate by factor and sector" head={["Factor", "Overall", ...sectors, "Sector gap"]} min={Math.max(480, 100 * (sectors.length + 3))}
      rows={Object.entries(f).map(([k, v]) => { const r = blk(v) ?? {}, by = blk(r.by_sector) ?? {}; return [k, pct(r.missing_rate), ...sectors.map(s => pct(blk(by[s])?.rate)), `${pct(r.sector_rate_gap)}${r.sector_associated === true ? " (sector-associated)" : ""}`]; })} />
    <p className="text-sm">{typeof b.bias_note === "string" ? b.bias_note : "No factor shows a missingness gap between sectors above the reporting limit. Missing values are dropped, never filled."}</p></div>;
}
function Cohorts({ diag }: { diag: Block }) {
  const b = blk(diag.cohorts), pop = blk(diag.population);
  if (!ok(b)) return <Honest b={b} title="Cohort sizes and suppression" diag={diag} />;
  return <div className="space-y-2 rounded border border-border p-3" data-testid="diag-cohort-sizes">
    <BlockHeader title="Cohort sizes and suppression" state={b.state} window={diag.observation_window} cutoff={diag.available_at_cutoff} />
    <p className="text-sm">Minimum cohort size {textOf(b.min_cohort_size)} · single-member sector dates {textOf(b.single_member_sector_dates)} · sector size quartiles {Array.isArray(b.sector_size_quartiles) ? b.sector_size_quartiles.map(x => textOf(x)).join(" / ") : "not available"}{pop ? ` · decision dates ${textOf(pop.decision_dates)} (usable ${textOf(pop.usable_dates)}, blocked ${textOf(pop.blocked_dates)}), mean eligible listings ${fx(pop.mean_eligible, 1)}` : ""}</p>
    <Table label="Suppressed factor values by reason" head={["Reason", "Count"]} rows={Object.entries(blk(b.suppressed_factor_values_by_reason) ?? {}).map(([k, v]) => [words(k), textOf(v)])} />
    <p className="text-sm text-muted">{textOf(b.small_cohort_limitations)}</p></div>;
}
function Ties({ diag }: { diag: Block }) {
  const b = blk(diag.ties);
  if (!ok(b)) return <Honest b={b} title="Ties" diag={diag} />;
  return <div className="space-y-2 rounded border border-border p-3" data-testid="diag-ties">
    <BlockHeader title="Ties" state={b.state} window={diag.observation_window} cutoff={diag.available_at_cutoff} />
    <Table label="Tied values by factor" head={["Factor", "Tied values", "Values"]} rows={Object.entries(blk(b.factors) ?? {}).map(([k, v]) => [k, textOf(blk(v)?.tied_values), textOf(blk(v)?.values)])} />
    <p className="text-sm">{textOf(b.handling)} · order-independence check: {textOf(b.order_independent_check)}</p></div>;
}
function Stability({ diag }: { diag: Block }) {
  const b = blk(diag.rank_stability), o = blk(diag.rank_overlap), d = blk(diag.cohort_drift);
  return <div className="space-y-3 rounded border border-border p-3" data-testid="diag-rank-stability-and-drift">
    <BlockHeader title="Rank stability, top-fraction overlap and cohort drift" state={b?.state ?? "UNAVAILABLE"} window={diag.observation_window} cutoff={diag.available_at_cutoff} />
    {ok(b) ? <Table label="Rank stability by factor" head={["Factor", "Mean consecutive rank correlation", "Pairs"]} rows={Object.entries(blk(b.factors) ?? {}).map(([k, v]) => [k, fx(blk(v)?.mean_consecutive_rank_correlation), textOf(blk(v)?.n_pairs)])} /> : <p className="text-sm">Rank stability: {words(textOf(b?.state))}.</p>}
    {ok(o) ? <Table label="Top-fraction overlap between factor pairs" head={["Pair", "Mean overlap", "Dates"]} rows={Object.entries(blk(o.pairs) ?? {}).map(([k, v]) => [k, pct(blk(v)?.mean_top_fraction_overlap), textOf(blk(v)?.n_dates)])} /> : <p className="text-sm">Overlap: {words(textOf(o?.state))}.</p>}
    {ok(d) ? <><Table label="Population stability index, first versus second half" head={["Factor", "PSI"]} rows={Object.entries(blk(d.factors) ?? {}).map(([k, v]) => [k, fx(blk(v)?.psi_first_vs_second_half)])} /><p className="text-sm">Mean listing-set Jaccard overlap {fx(d.listing_set_jaccard_mean)}</p></> : <p className="text-sm">Cohort drift: {words(textOf(d?.state))} {typeof d?.reason === "string" ? `(${words(d.reason)})` : ""}.</p>}
  </div>;
}
function Regimes({ diag }: { diag: Block }) {
  const b = blk(diag.volatility_regimes);
  if (!ok(b)) return <Honest b={b} title="Volatility regimes" diag={diag} />;
  const lookbacks = Object.entries(blk(b.lookbacks) ?? {});
  return <div className="space-y-3 rounded border border-border p-3" data-testid="diag-volatility-regimes">
    <BlockHeader title="Volatility regimes" state={b.state} window={diag.observation_window} cutoff={diag.available_at_cutoff} />
    <p className="text-sm text-muted">{textOf(b.rule)}</p>
    {lookbacks.length === 0 && <p className="text-sm">No regime lookback was registered for this study.</p>}
    {lookbacks.map(([lb, v]) => { const r = blk(v) ?? {}, labels = blk(r.labels) ?? {}, dates = Object.keys(labels), ic = blk(r.ic_by_regime) ?? {};
      return <div key={lb} className="space-y-2"><h5 className="font-medium">Lookback {lb} sessions</h5>
        <p className="text-sm">Transitions {textOf(r.transitions)} · mean run length {fx(r.mean_run_length_dates, 2)} dates · unknown-regime dates {textOf(r.unknown_dates)}</p>
        <Table label={`Mean IC by regime, lookback ${lb}`} head={["Regime", "Mean IC", "Dates"]} rows={Object.entries(ic).map(([g, x]) => [g, fx(blk(x)?.mean_ic), textOf(blk(x)?.n_dates)])} />
        <Chart title={`Regime timeline, lookback ${lb}`} summary="1 marks a HIGH-volatility date, 0 a LOW-volatility date; unknown dates are gaps. The table below lists every date." labels={dates} series={[{ name: "HIGH = 1, LOW = 0", values: dates.map(d => (labels[d] === "HIGH" ? 1 : labels[d] === "LOW" ? 0 : null)) }]} bars fmt={v => (v >= 0.5 ? "HIGH" : "LOW")} />
        <details><summary className="min-h-11 cursor-pointer py-2 text-sm">Regime label for every date ({dates.length})</summary><Table label={`Regime timeline table, lookback ${lb}`} head={["Date", "Regime"]} rows={dates.map(d => [d, typeof labels[d] === "string" ? String(labels[d]) : "unknown (insufficient history)"])} /></details></div>; })}
  </div>;
}
function Sensitivity({ diag }: { diag: Block }) {
  const w = blk(diag.weight_sensitivity), win = blk(diag.window_sensitivity), o = blk(diag.outlier_sensitivity), c = blk(diag.corporate_action_sensitivity);
  const sect = (title: string, b: Block, body: () => React.ReactNode) => <div className="space-y-1" data-testid={`diag-${title.toLowerCase().replaceAll(" ", "-")}`}><BlockHeader title={title} state={b?.state ?? "UNAVAILABLE"} reason={b?.reason} window={diag.observation_window} cutoff={diag.available_at_cutoff} />
    {ok(b) ? body() : <p className="text-sm">{b?.state === "NOT_REQUESTED" ? "NOT_REQUESTED: not part of the preregistered specification." : "UNAVAILABLE: not computed."}</p>}</div>;
  return <div className="space-y-4 rounded border border-border p-3" data-testid="diag-sensitivity">
    {sect("Weight sensitivity", w, () => <p className="text-sm">{textOf(w?.draws)} random weight draws · mean IC min {fx(w?.mean_ic_min)} · median {fx(w?.mean_ic_median)} · max {fx(w?.mean_ic_max)} · sd {fx(w?.mean_ic_sd)}</p>)}
    {sect("Window sensitivity", win, () => <Table label="Mean IC by horizon" head={["Horizon (sessions)", "Mean IC", "Dates"]} rows={Object.entries(blk(win?.by_horizon_sessions) ?? {}).map(([k, v]) => [k, fx(blk(v)?.mean_ic), textOf(blk(v)?.n_dates)])} />)}
    {sect("Outlier sensitivity", o, () => <Table label="Mean IC by clip constant" head={["Clip constant", "Mean IC", "Dates"]} rows={Object.entries(blk(o?.by_clip_c) ?? {}).map(([k, v]) => [k, fx(blk(v)?.mean_ic), textOf(blk(v)?.n_dates)])} />)}
    {sect("Corporate-action sensitivity", c, () => <p className="text-sm">{textOf(c?.labels_changed_by_adjustment)} of {textOf(c?.labels)} labels change under split adjustment ({pct(c?.share)}); maximum absolute difference {fx(c?.max_abs_difference, 6)}. {textOf(c?.note)}</p>)}
  </div>;
}
function Quality({ diag }: { diag: Block }) {
  const b = blk(diag.data_quality);
  if (!ok(b)) return <Honest b={b} title="Data quality" diag={diag} />;
  const dates = Array.isArray(b.dates) ? b.dates.filter(isBlock) : [];
  return <div className="space-y-2 rounded border border-border p-3" data-testid="diag-data-quality">
    <BlockHeader title="Data quality" state={b.state} window={diag.observation_window} cutoff={diag.available_at_cutoff} />
    <p className="text-sm">Blocked dates {textOf(b.blocked_dates)} · coverage-change dates {textOf(b.coverage_change_dates)} · dates listed {dates.length}</p>
    <details><summary className="min-h-11 cursor-pointer py-2 text-sm">Per-date eligibility and gaps</summary>
      <Table label="Per-date data quality" head={["Session", "State", "Eligible", "Validity", "Saved generation", "Coverage change", "Gaps"]} min={760} rows={dates.map(r => [textOf(r.session), textOf(r.state), textOf(r.eligible), textOf(r.validity), textOf(r.saved_generation), textOf(r.coverage_change_flag), Array.isArray(r.gaps) && r.gaps.length ? r.gaps.map(textOf).join("; ") : "none"])} /></details></div>;
}
export function Diagnostics({ study }: { study: Study }) {
  const names = isBlock(study.spec.features) && Array.isArray(study.spec.features.names) ? study.spec.features.names.map(String) : [];
  const sources: [string, string, Block | null][] = [["test", "Locked test window", isBlock(study.test?.diagnostics) ? study.test.diagnostics : null], ["pool", "Research pool (selection window)", isBlock(study.selection?.diagnostics) ? study.selection.diagnostics : null]];
  const [chosen, setChosen] = useState(sources[0][2] ? "test" : "pool");
  const [key, title, diag] = sources.find(x => x[0] === chosen) ?? sources[0];
  return <div className="space-y-5">
    <p className="text-sm">Diagnostics DESCRIBE the inputs. They never change a candidate and are not evidence of predictive value. Each block states its own validity, observation window and information cutoff.</p>
    <fieldset className="space-y-1"><legend className="text-sm font-medium">Diagnostics window</legend><div className="flex flex-wrap gap-4 text-sm">
      {sources.map(([k, t]) => <label key={k} className="flex min-h-11 items-center gap-2"><input type="radio" name="diag-window" checked={chosen === k} onChange={() => setChosen(k)} />{t}</label>)}</div></fieldset>
    <section className="space-y-3" aria-labelledby={`diag-${key}-h`} data-testid={`diagnostics-${key}`}>
      <h3 id={`diag-${key}-h`} className="text-lg font-semibold">{title}</h3>
      {!diag ? <p className="rounded border border-border p-3 text-sm">NOT_REQUESTED: diagnostics for this window do not exist{key === "pool" ? " (they are written when a candidate is selected)" : " (they are written by the single locked test)"}, or the study ended before they were computed.</p> : <>
        <p className="text-sm" data-testid={`diag-validity-${key}`}>Overall validity: <strong>{words(textOf(blk(diag.validity).state))}</strong> · Observation window: {Array.isArray(diag.observation_window) ? diag.observation_window.map(textOf).join(" to ") : "not available"} · Information cutoff: {textOf(diag.available_at_cutoff)} · Labels used: {textOf(diag.labels_used)} · Version {textOf(diag.version)}</p>
        {Array.isArray(blk(diag.validity).reasons) && (blk(diag.validity).reasons as Json[]).length > 0 && <p className="text-sm">Reasons: {(blk(diag.validity).reasons as Json[]).map(textOf).join("; ")}</p>}
        <Correlation diag={diag} names={names} /><Missingness diag={diag} /><Cohorts diag={diag} /><Ties diag={diag} /><Stability diag={diag} /><Regimes diag={diag} /><Sensitivity diag={diag} /><Quality diag={diag} /></>}
    </section>
  </div>;
}
