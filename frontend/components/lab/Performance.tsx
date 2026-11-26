"use client";
import type { FactorRes, Report, Sim, Spec } from "@/lib/lab/api";
import { asNum, asStr, at, dec, fixed, isObj, metric, money, pct, plain, stateWord, words, type Fmt } from "@/lib/lab/format";
import { reasonText, type Json } from "@/lib/lab/parse";
import { Chart, Strip } from "./Charts";
import { Dl, Note, Region, Section, Th, cell } from "./ui";
import type { PriorExposure } from "@/lib/lab/api";

export const METRIC_FMT: Record<string, Fmt> = { TOTAL_RETURN: pct, EXCESS_TOTAL_RETURN: pct, SHARPE: fixed(2), MEAN_IC: fixed(3) };
const KEY: Record<string, string> = { TOTAL_RETURN: "total_return", EXCESS_TOTAL_RETURN: "excess_total_return", SHARPE: "sharpe", MEAN_IC: "mean_ic" };

/** An interval with everything that qualifies it, or the explicit reason there is none. */
export function intervalText(i: Json | undefined, fmt: Fmt): string {
  if (!isObj(i)) return "no interval available (this metric has no bootstrap interval in this report)";
  if (asStr(i.state) !== "AVAILABLE") return `no interval available (${stateWord(asStr(i.state))}${i.reason ? `: ${reasonText(asStr(i.reason))}` : ""})`;
  const lo = asNum(i.low), hi = asNum(i.high); if (lo === null || hi === null) return "no interval available (bounds undefined)";
  if (asStr(i.method) === "GAP_BATCH_STUDENT_T_V1") return `${fmt(lo)} to ${fmt(hi)} (${pct(asNum(i.level), 0)} approximate interval for the retained-batch mean; gap-separated Student t, ${asStr(i.batches)} batches, ${asStr(i.retained)} retained, ${asStr(i.discarded)} discarded, batch and gap length ${asStr(i.block_length)}, df ${asStr(i.df)}). ${asStr(i.assumption)} ${asStr(i.qualification)}`;
  return `${fmt(lo)} to ${fmt(hi)} (${pct(asNum(i.level), 0)} interval, moving-block bootstrap, block length ${asStr(i.block_length)}, ${asStr(i.resamples)} resamples, n ${asStr(i.n)})`;
}
/** The single use was consumed by a test that could not complete: said plainly, with no number in its place. */
export function FailedNote({ report }: { report: Report }) {
  return <Section id="failed" title="This test could not complete"><Note>The window was evaluated and the evaluation failed ({words(report.failure?.reason)}{report.failure?.detail ? `: ${report.failure.detail}` : ""}). The single use of the held-out window is consumed, so it cannot be run again, and no result exists for it. This is recorded rather than retried or hidden.</Note>
    {report.prior_test_exposure.length > 0 && <ExposureNote x={report.prior_test_exposure} />}</Section>;
}
export function ExposureNote({ x }: { x: PriorExposure[] }) {
  return <p data-testid="report-exposure" className="break-words rounded border-2 border-warn p-3 text-sm"><strong>This held-out window was already used by other experiments: it is not untouched.</strong> {x.map(e => `${e.experiment_id} (${e.test_window.join(" to ")}${e.same_family ? ", same family" : ""})`).join("; ")}.</p>;
}
/** Whether the book held enough positions for its numbers to mean anything; when it did not, every dependent number is undefined with this reason. */
export function GateNotice({ gate, kind }: { gate: Json | undefined; kind: "book" | "factor" }) {
  if (!isObj(gate)) return null;
  const failed = asStr(gate.state) === "FAILED", reason = words(asStr(gate.reason));
  const counts = kind === "book" ? `${asStr(gate.covered_decisions)} of ${asStr(gate.decisions)} decisions held a position (coverage ${pct(asNum(gate.coverage), 0)}, minimum ${pct(asNum(gate.minimum), 0)}; ${asStr(gate.market_fills)} market fills, ${asStr(gate.thin_decisions)} thin, ${asStr(gate.empty_target_decisions)} empty, ${asStr(gate.skipped_decisions)} skipped; stale share ${pct(asNum(gate.stale_share), 0)})`
    : `${asStr(gate.defined_cross_sections)} of ${asStr(gate.decisions)} decisions had a defined cross-section (coverage ${pct(asNum(gate.coverage), 0)}, minimum ${pct(asNum(gate.minimum), 0)}; outcome coverage ${pct(asNum(gate.outcome_coverage), 0)}, minimum ${pct(asNum(gate.minimum_outcome_coverage), 0)})`;
  return failed ? <p role="note" data-testid="coverage-gate" className="break-words rounded border-2 border-warn p-3 text-sm"><strong>{kind === "book" ? "This book never held, or rarely held, a position." : "Too few cross-sections or outcomes were defined."}</strong> Reason: {reason}. {counts}. The returns, ratios and drawdown that depend on it are undefined, not zero.</p>
    : <p data-testid="coverage-gate" className="break-words text-sm text-muted">Coverage gate passed: {counts}.</p>;
}
export function ValidityLine({ dv }: { dv: Json | undefined }) {
  if (!isObj(dv)) return <span>not reported</span>;
  const gaps = Array.isArray(dv.gaps) ? dv.gaps.map(g => words(asStr(g as Json))).join(", ") : "";
  return <span data-testid="data-validity">worst replay validity {words(asStr(dv.worst_replay_validity)) || "unknown"}; gaps {gaps || "none"}; coverage of inactive and delisted listings {dv.inactive_listings_coverage_declared === true ? "declared" : dv.inactive_listings_coverage_declared === false ? "NOT declared" : "unknown"}; survivorship-bias-free: no</span>;
}
export const WINDOW_NOTE = (label: string) => label.endsWith("|TEST") ? "Held-out test window: evaluated once, not used by this experiment’s search." : "Validation window from the search: used to choose among configurations, so not an unbiased estimate.";

function Counts({ m }: { m: Json | undefined }) {
  const s = at(m, "samples"); if (!isObj(s)) return null;
  const items = Object.entries(s).map(([k, v]) => [words(k), typeof v === "number" ? (k.includes("coverage") ? pct(v, 1) : String(v)) : asStr(v)] as [string, string]);
  return <Dl items={items} />;
}

const ROWS: [string, string, Fmt, string?][] = [["Total return", "total_return", pct], ["Excess total return over the benchmark", "excess_total_return", pct], ["Annualised return", "annualised_return", pct], ["Sharpe ratio (annualised)", "sharpe", fixed(2)], ["Volatility (annualised)", "volatility", pct],
  ["Information ratio", "information_ratio", fixed(2)], ["Tracking error (annualised)", "tracking_error", pct], ["Beta to the benchmark", "beta", fixed(2)], ["Maximum drawdown (depth)", "max_drawdown", pct, "depth"], ["Turnover per rebalance", "turnover", pct],
  ["Exposure (mean invested share)", "exposure", pct], ["Concentration (Herfindahl)", "concentration", fixed(3)], ["Hit rate", "hit_rate", pct]];

export function Performance({ report, spec }: { report: Report; spec: Spec }) {
  if (report.status === "FAILED") return <FailedNote report={report} />;
  const s = report.strategy as Sim, m = s.metrics, u = report.uncertainty as Record<string, Json>, nc = report.negative_control as NonNullable<Report["negative_control"]>;
  const pm = KEY[spec.primary_metric], fmtP = METRIC_FMT[spec.primary_metric] ?? plain;
  const bench = report.benchmark, base = report.baselines ?? {};
  const names: [string, string][] = [["EQUAL_WEIGHT", "Equal weight (baseline)"], ["PRICE_MOMENTUM_126", "126-session price momentum (baseline)"]];
  const strat = report.primary_value, k = strat === null ? 0 : nc.control_values.filter(v => v >= strat).length, drawsN = nc.control_values.length;
  const hit = at(m, "hit_rate"), costs = at(m, "costs"), cap = at(m, "capacity"), conc = at(m, "concentration"), reg = at(m, "regime_sensitivity"), sec = at(m, "sector_sensitivity"), turn = at(m, "turnover");
  const hacM = at(u, "mean_daily_return_hac");
  return <div className="min-w-0 space-y-5">
    <Section id="perf-head" title="Headline and sample" hint={`${WINDOW_NOTE(report.label)} Segment ${asStr(at(s.segment, "start"))} to ${asStr(at(s.segment, "end"))} (${asStr(at(s.segment, "sessions"))} sessions).`}>
      {!report.label.endsWith("|TEST") && <Note>SELECTED ON VALIDATION: not an unbiased estimate</Note>}
      <Dl items={[[`${words(spec.primary_metric)} (primary)`, <span key="v" data-testid="headline-value"><strong>{metric(m[pm], fmtP)}</strong></span>],
        ["Uncertainty", <span key="i" data-testid="headline-interval">{spec.primary_metric === "SHARPE" ? intervalText(at(u, "sharpe_interval"), fixed(2)) : "no interval available (no interval is claimed for this headline; see retained-batch mean inference)"}</span>],
        ["Decisions", `${asStr(at(s.decision_counts, "decisions"))} (skipped ${asStr(at(s.decision_counts, "skipped"))}, empty target ${asStr(at(s.decision_counts, "empty_target"))})`]]} />
      <GateNotice gate={m.coverage_gate} kind="book" />
      <Dl items={[["Data validity", <ValidityLine key="v" dv={s.data_validity} />]]} />
      {report.prior_test_exposure.length > 0 && <ExposureNote x={report.prior_test_exposure} />}
      <Counts m={m} />
      <p className="text-sm text-muted">A small number of observations from an invented market: read these as a demonstration of the calculations, not as a finding.</p>
    </Section>

    <Section id="perf-curve" title="Equity and drawdown">
      <Chart title="Equity: strategy and benchmark buy-and-hold" summary={`Strategy ends at ${money(s.curve[s.curve.length - 1]?.equity)} and the benchmark at ${money(s.curve[s.curve.length - 1]?.benchmark)} from ${money(s.curve[0]?.equity)}.`} labels={s.curve.map(c => c.session)}
        series={[{ name: "Strategy (net of assumed costs)", values: s.curve.map(c => c.equity) }, { name: "Benchmark buy-and-hold (no costs, not tradable)", values: s.curve.map(c => c.benchmark), dash: "5 3" }]} />
      {isObj(bench) && <p className="text-sm text-muted">{asStr(bench.definition)}. Benchmark total return: {metric(bench.total_return, pct)}.</p>}
      <Chart title="Drawdown of the strategy" summary="Distance below the running peak, as a fraction." labels={s.curve.map(c => c.session)} series={[{ name: "Drawdown", values: s.drawdown }]} fmt={v => pct(v)} zero />
    </Section>

    <Section id="perf-metrics" title="Metrics and baselines" hint="Every value shows its state. An undefined value is described, never replaced by zero.">
      <Region label="Performance metrics" min={760}><caption className="p-2 text-left">Strategy against two simple baselines run over the same window with the same costs.</caption>
        <thead><tr><Th>Metric</Th><Th>Strategy</Th>{names.map(([, n]) => <Th key={n}>{n}</Th>)}</tr></thead>
        <tbody>{ROWS.map(([label, key, fmt, sub]) => <tr key={key} className="border-t border-border"><Th scope="row">{label}</Th><td className={cell}>{metric(m[key], fmt, sub ?? "value")}</td>
          {names.map(([b]) => <td key={b} className={cell}>{isObj(base[b]) ? metric(at(base[b], "metrics", key), fmt, sub ?? "value") : "not run"}</td>)}</tr>)}</tbody></Region>
      <Dl items={[["Hit rate", `${metric(hit, pct)} of ${asStr(at(hit, "n"))} periods (n); a hit is: ${asStr(at(hit, "target")) === "BEATS_BENCHMARK" ? "the period return is above the benchmark's" : "the period return is positive"}`],
        ["Concentration", isObj(conc) ? `${metric(conc, fixed(3))}; effective names ${dec(at(conc, "effective_names"), 1)}; largest weight ${isObj(conc) && asNum(conc.max_weight) !== null ? pct(asNum(conc.max_weight) as number) : "undefined"}. ${asStr(at(conc, "definition"))}` : "not reported"]]} />
    </Section>

    <Section id="perf-unc" title="Uncertainty" hint="Mean inference uses gap-separated batches under a stationary short-memory assumption. At least eight batches are required. Nonlinear bootstrap intervals are uncalibrated and withheld; HAC is descriptive only.">
      <Region label="Intervals" min={680}><thead><tr><Th>Quantity</Th><Th>Point</Th><Th>Interval</Th></tr></thead>
        <tbody>{([["Sharpe ratio", "sharpe_interval", fixed(2)], ["Mean daily return", "mean_daily_return_interval", fixed(5)]] as [string, string, Fmt][]).map(([l, key, f]) => <tr key={key} className="border-t border-border"><Th scope="row">{l}</Th><td className={cell}>{metric(at(u, key), f, "point")}</td><td className={cell}>{intervalText(at(u, key), f)}</td></tr>)}</tbody></Region>
      <Note>{intervalText(at(u, "primary_inference"), fixed(5))} Estimand: {asStr(u.primary_null_definition)}. This interval concerns retained observations, not the headline nonlinear metric.</Note>
      <Dl items={[["Mean daily return, HAC", isObj(hacM) && asStr(hacM.state) === "AVAILABLE" ? `mean ${dec(hacM.mean, 5)}, standard error ${dec(hacM.se, 5)}, t ${dec(hacM.t, 2)}, ${asStr(hacM.lags)} lags, n ${asStr(hacM.n)}` : metric(hacM)],
        ["p-value", asNum(u.p_value_primary_null) === null ? `not available (the series has ${asStr(u.series_n)} observations)` : `${(asNum(u.p_value_primary_null) as number).toFixed(4)} (series n ${asStr(u.series_n)}, block length ${asStr(u.block_length)})`],
        ["What that p-value is", asStr(u.primary_null_definition) || "not stated"]]} />
      <Note>A single p-value says nothing about the many configurations tried before it; see the walk-forward tab for the adjusted values and the Reality Check.</Note>
    </Section>

    <Section id="perf-control" title="Negative control: seeded random draws" hint={asStr(nc.selector)}>
      <Strip title={`Strategy against random draws (${words(asStr(nc.primary_metric))})`} strategy={strat} draws={nc.control_values} fmt={fmtP} />
      <p className="break-words text-sm" data-testid="control-summary">{strat === null ? "The strategy value is undefined, so it cannot be compared." : `${k} of ${drawsN} random draws did at least as well as the strategy (${drawsN ? pct(k / drawsN, 1) : "n/a"}); the reported share with the strategy counted among them is ${asNum(nc.p_value_control_at_least_strategy) === null ? "undefined" : (asNum(nc.p_value_control_at_least_strategy) as number).toFixed(3)}.`} Draws requested {asStr(nc.draws_requested)}, defined {asStr(nc.draws_defined)}, seed {asStr(nc.seed_base)}.</p>
      <p className="break-words text-sm text-muted">{asStr(nc.note)}</p>
    </Section>

    <Section id="perf-costs" title="Costs, taxes, turnover and capacity">
      <Dl items={[["Cost schedule", `${asStr(at(costs, "schedule_label"))} — status ${asStr(at(costs, "schedule_status"))}`], ["Charges paid", money(asNum(at(costs, "charges")))], ["Taxes paid", money(asNum(at(costs, "taxes")))], ["Cost drag", `${dec(at(costs, "drag_bps_of_average_equity"), 2)} basis points of average equity`],
        ["Turnover", isObj(turn) ? `${metric(turn, pct)} per rebalance; annualised one-way ${dec(at(turn, "annualised_one_way"), 2)}; traded value ${money(asNum(at(turn, "traded_value")))}` : "not reported"],
        ["Capacity", isObj(cap) ? `largest participation ${pct(asNum(cap.max_participation_observed), 1)} against a cap of ${pct(asNum(cap.participation_cap), 1)}; ${asStr(cap.fills_clipped_by_liquidity)} fills clipped by liquidity` : "not reported"], ["Capacity note", asStr(at(cap, "note"))],
        ["Accounting", isObj(s.reconciliation) && s.reconciliation.ok === true ? "reconciled: cash, charges, taxes and net-result identities hold" : "reconciliation failed or is not reported"]]} />
      <Dl items={[["Regimes", isObj(reg) && isObj(reg.groups) ? Object.entries(reg.groups).map(([g, v]) => `${words(g)}: ${isObj(v) ? `${asStr(v.periods)} periods, mean ${pct(asNum(v.mean_period_return))}` : ""}`).join("; ") || "no periods" : metric(reg)], ["Regime definition", asStr(at(reg, "definition"))], ["Sector sensitivity", metric(sec)]]} />
    </Section>
  </div>;
}

export function Factor({ report, spec }: { report: Report; spec: Spec }) {
  if (report.status === "FAILED") return <FailedNote report={report} />;
  const f = report.factor as FactorRes, m = f.metrics, u = report.uncertainty as Record<string, Json>, nc = report.negative_control as NonNullable<Report["negative_control"]>, fmt = fixed(3);
  const ic = at(m, "mean_ic"), hacM = at(m, "mean_ic_hac"), iv = at(m, "mean_ic_interval"), reg = at(m, "regime_sensitivity"), sec = at(m, "sector_sensitivity"), hit = at(m, "hit_rate"), ov = asNum(at(m, "overlap_factor")) ?? 1;
  const strat = report.primary_value, k = strat === null ? 0 : nc.control_values.filter(v => v >= strat).length, drawsN = nc.control_values.length;
  return <div className="min-w-0 space-y-5">
    <Section id="fac-head" title="Headline and sample" hint={`${WINDOW_NOTE(report.label)} Segment ${asStr(at(f.segment, "start"))} to ${asStr(at(f.segment, "end"))} (${asStr(at(f.segment, "sessions"))} sessions).`}>
      {!report.label.endsWith("|TEST") && <Note>SELECTED ON VALIDATION: not an unbiased estimate</Note>}
      <Dl items={[["Mean information coefficient (primary)", <span key="v" data-testid="headline-value"><strong>{metric(ic, fmt)}</strong></span>], ["Uncertainty", <span key="i" data-testid="headline-interval">{intervalText(iv, fmt)}</span>],
        ["Return label", words(asStr(at(m, "return_label")))], ["Observations", `${asStr(at(m, "ic_count"))} cross-sections (nominal); ${asStr(at(m, "independent_label_count"))} non-overlapping mechanical labels (residual dependence may remain)`], ["Outcomes", `${asStr(at(m, "samples", "outcomes"))} with a realized return; coverage ${pct(asNum(at(m, "samples", "coverage")), 1)}; missing ${asStr(at(m, "samples", "missing_outcomes"))}`]]} />
      <GateNotice gate={m.coverage_gate} kind="factor" />
      <Dl items={[["Data validity", <ValidityLine key="v" dv={m.data_validity} />]]} />
      {report.prior_test_exposure.length > 0 && <ExposureNote x={report.prior_test_exposure} />}
      <p className="text-sm text-muted">The information coefficient is the rank correlation between the signal on a decision date and the later return. With so few cross-sections it is a demonstration of the calculation, not a finding.</p>
      {ov > 1 && <Note>Labels overlap (factor {ov}): each return window is {ov} times longer than the step between decisions, so the {asStr(at(m, "ic_count"))} nominal observations are worth about {asStr(at(m, "independent_label_count"))} non-overlapping ones; residual dependence can remain. The naive t-statistic is not reported because it is invalid under overlap.</Note>}
    </Section>
    <Section id="fac-ic" title="Information coefficient over time">
      <Chart title="Information coefficient per decision date" summary={`${f.ic_series.length} values.`} labels={f.ic_dates} series={[{ name: "IC", values: f.ic_series }]} bars zero fmt={fixed(2)} />
      <Note>HAC values are descriptive diagnostics, not calibrated tests. Inferential results require the preregistered controlled synthetic domain and enough separated batches.</Note>
      <Dl items={[["Mean IC, HAC", isObj(hacM) && asStr(hacM.state) === "AVAILABLE" ? `mean ${dec(hacM.mean, 4)}, standard error ${dec(hacM.se, 4)}, t ${dec(hacM.t, 2)}, ${asStr(hacM.lags)} lags, n ${asStr(hacM.n)}` : `${metric(hacM)}${isObj(hacM) ? ` (n ${asStr(hacM.n)}, ${asStr(hacM.lags)} lags)` : ""}`],
        ["p-value", asNum(u.p_value_primary_null) === null ? `not available (the series has ${asStr(u.series_n)} observations)` : `${(asNum(u.p_value_primary_null) as number).toFixed(4)} (series n ${asStr(u.series_n)}, block length ${asStr(u.block_length)})`], ["What that p-value is", asStr(u.primary_null_definition) || "not stated"],
        ["Hit rate", `${metric(hit, pct)} of ${asStr(at(hit, "n"))} names-in-periods (n); target ${words(asStr(at(hit, "target")))}`], ["Sector sensitivity", metric(sec)], ["Regime definition", asStr(at(reg, "definition"))]]} />
      {isObj(reg) && isObj(reg.groups) && <Region label="Regime table" min={420}><thead><tr><Th>Regime</Th><Th>Periods</Th><Th>Mean IC</Th></tr></thead><tbody>{Object.entries(reg.groups).map(([g, v]) => <tr key={g} className="border-t border-border"><Th scope="row">{words(g)}</Th><td className={cell}>{asStr(at(v, "periods"))}</td><td className={cell}>{dec(at(v, "mean_ic"), 3)}</td></tr>)}</tbody></Region>}
    </Section>
    <Section id="fac-periods" title="Periods">
      <Region label="Factor periods" min={980}><thead><tr><Th>Decision</Th><Th>Entry</Th><Th>Exit</Th><Th>Eligible</Th><Th>Signals</Th><Th>Outcomes</Th><Th>IC</Th><Th>Top-n return</Th><Th>Universe return</Th><Th>Spread</Th><Th>Hits</Th><Th>Regime</Th></tr></thead>
        <tbody>{f.periods.map((p, i) => <tr key={i} className="border-t border-border"><Th scope="row">{asStr(p.decision_session)}</Th><td className={cell}>{asStr(p.entry_session)}</td><td className={cell}>{asStr(p.exit_session)}</td><td className={cell}>{asStr(p.n_eligible)}</td><td className={cell}>{asStr(p.n_signals)}</td><td className={cell}>{asStr(p.n_outcomes)}</td>
          <td className={cell}>{metric(p.ic, fmt)}</td><td className={cell}>{asNum(p.top_n_mean_return) === null ? "undefined" : pct(asNum(p.top_n_mean_return) as number)}</td><td className={cell}>{asNum(p.universe_mean_return) === null ? "undefined" : pct(asNum(p.universe_mean_return) as number)}</td><td className={cell}>{metric(p.spread, pct)}</td><td className={cell}>{asStr(p.hits)} of {asStr(p.hit_n)}</td><td className={cell}>{words(asStr(p.regime))}</td></tr>)}</tbody></Region>
      <p className="text-sm text-muted">The spread between top and bottom buckets is a diagnostic of ordering only; it ignores borrowing, shorting limits and costs and is not a tradable portfolio.</p>
    </Section>
    <Section id="fac-control" title="Negative control: seeded random orderings" hint={asStr(nc.selector)}>
      <Strip title="Strategy against random orderings (mean IC)" strategy={strat} draws={nc.control_values} fmt={fmt} />
      <p className="break-words text-sm" data-testid="control-summary">{strat === null ? "The strategy value is undefined." : `${k} of ${drawsN} random orderings did at least as well (${drawsN ? pct(k / drawsN, 1) : "n/a"}); reported share with the strategy counted among them ${asNum(nc.p_value_control_at_least_strategy) === null ? "undefined" : (asNum(nc.p_value_control_at_least_strategy) as number).toFixed(3)}.`} Draws requested {asStr(nc.draws_requested)}, defined {asStr(nc.draws_defined)}.</p>
      <p className="text-sm text-muted">{asStr(nc.note)} Configuration: {words(spec.hit_target)}.</p>
    </Section>
  </div>;
}
