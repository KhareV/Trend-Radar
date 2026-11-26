"use client";
import type { Experiment } from "@/lib/lab/api";
import { asNum, asStr, at, available, fixed, metric, plain, words } from "@/lib/lab/format";
import { Dl, Note, Section, Badge } from "./ui";
import { ExposureNote, METRIC_FMT, intervalText } from "./Performance";

export const CLAIM_SENTENCE = "No claim of alpha, future returns, survivorship-bias-freedom, empirical validation or model promotion is made.";
export function SyntheticBanner({ labels }: { labels: string[] }) {
  if (!labels.includes("SYNTHETIC_EXAMPLE")) return <div role="note" className="rounded border-2 border-warn p-3 text-sm">Data provenance not declared — treat every number as unverified.</div>;
  return <div role="note" aria-label="Synthetic data" data-testid="synthetic-banner" className="rounded border-2 border-warn p-3 text-sm"><strong>SYNTHETIC_EXAMPLE.</strong> Every price, membership and calendar behind these results is invented. They demonstrate that the code and the interface work; they say nothing about any real market.</div>;
}
export function ExposureWarning({ exp }: { exp: Experiment }) {
  const x = exp.manifest?.prior_test_exposure ?? [];
  if (exp.test_status !== "PREVIOUSLY_EXPOSED_WINDOW" && !x.length) return null;
  return <div role="note" data-testid="exposure-warning" className="rounded border-2 border-warn p-3 text-sm"><strong>This held-out window is NOT untouched.</strong> {x.length} earlier experiment{x.length === 1 ? " has" : "s have"} already consumed a test window that overlaps it on the same universe and benchmark: {x.map(e => `${e.experiment_id} (${e.test_window.join(" to ")}${e.same_family ? ", same family" : ""})`).join("; ")}. Its result cannot be read as a fresh out-of-sample test.</div>;
}
export function costStatus(e: Experiment) { return e.spec.cost_model.verified_source ? "USER_ASSERTED_VERIFIED" : "UNVERIFIED_ASSUMPTION"; }

export function Overview({ exp }: { exp: Experiment }) {
  const s = exp.spec, v = exp.validity, t = exp.test;
  if (exp.results_withheld) return <Section id="ov" title="Overview"><Note>Results withheld: {words(exp.results_withheld)}. The rights on the underlying data do not currently allow showing them, so nothing else about the results is shown.</Note>
    <Dl items={[["State", words(exp.state)], ["Validity", v ? v.status : "unknown"]]} /></Section>;
  const pm = { TOTAL_RETURN: "total_return", EXCESS_TOTAL_RETURN: "excess_total_return", SHARPE: "sharpe", MEAN_IC: "mean_ic" }[s.primary_metric] as string;
  const m = t ? (t.strategy ? t.strategy.metrics : t.factor?.metrics) : undefined, fmt = METRIC_FMT[s.primary_metric] ?? plain;
  const unc = t ? (s.primary_metric === "SHARPE" ? at(t.uncertainty ?? {}, "sharpe_interval") : s.primary_metric === "MEAN_IC" ? at(t.factor?.metrics, "mean_ic_interval") : undefined) : undefined;
  return <div className="min-w-0 space-y-5">
    <Section id="ov" title="Overview">
      <Dl items={[["Title", s.title], ["State", <strong key="s" data-testid="exp-state">{words(exp.state)}</strong>], ["Validity", v ? <span key="v" data-testid="validity"><strong>{v.status}</strong>{v.reasons.length ? ` — ${v.reasons.map(words).join(", ")}` : ""}</span> : "not assessed"],
        ["Labels", <span key="l" className="flex flex-wrap gap-1">{exp.labels.length ? exp.labels.map(l => <Badge key={l}>{l}</Badge>) : "none"}</span>], ["Mode", words(s.mode)], ["Hypothesis", s.hypothesis], ["Null hypothesis", s.null_hypothesis],
        ["Universe and benchmark", `${s.universe_id} against ${s.benchmark_id}`], ["Archive as of", s.archive_as_of], ["Cost schedule", `${s.cost_model.schedule_label} — ${costStatus(exp)}`], ["Held-out test", exp.test_status === "EVALUATED" ? "evaluated once; it cannot be run again or re-tuned" : exp.test_status === "LOCKED_UNTOUCHED" ? "locked and untouched; it will be evaluated once" : exp.test_status === "PREVIOUSLY_EXPOSED_WINDOW" ? "locked, but NOT untouched (see the warning); it will be evaluated once" : "not locked yet"],
        ["Experiments in this family", String(exp.family_experiments)]]} />
      <ExposureWarning exp={exp} />
      {exp.labels.includes("SURVIVORSHIP_COVERAGE_NOT_DECLARED") && <Note>SURVIVORSHIP_COVERAGE_NOT_DECLARED: the data did not declare whether delisted and inactive listings are covered, so results may reflect survivors only.</Note>}
      {v && v.status === "INVALIDATED" && <Note>This experiment is INVALIDATED: {v.meaning} It can no longer be searched or tested as recorded.{v.archive_advanced_since_as_of ? " The archive has advanced since the as-of instant." : ""}</Note>}
      {exp.feasibility.status === "BLOCKED" && <Note>This study is blocked and cannot be locked: {exp.feasibility.reasons.map(r => r.replaceAll("_", " ").toLowerCase()).join("; ")}.</Note>}
    </Section>
    {t && t.status === "FAILED" && <Section id="ov-headline" title="Held-out result (single use)"><Note>The held-out test could not complete ({words(t.failure?.reason)}{t.failure?.detail ? `: ${t.failure.detail}` : ""}). The single use is consumed and there is no result for this window.</Note>{t.prior_test_exposure.length > 0 && <ExposureNote x={t.prior_test_exposure} />}</Section>}
    {t && t.status !== "FAILED" && <Section id="ov-headline" title="Held-out result (single use)">
      <Dl items={[[words(s.primary_metric), <strong key="h" data-testid="ov-headline-value">{metric(at(m, pm), fmt)}</strong>], ["Uncertainty", s.primary_metric === "SHARPE" || s.primary_metric === "MEAN_IC" ? intervalText(unc, fixed(s.primary_metric === "MEAN_IC" ? 3 : 2)) : "no interval available (no interval is claimed for this headline; see retained-batch mean inference)"],
        ["Random draws at least as good", asNum(at(t.negative_control ?? {}, "p_value_control_at_least_strategy")) === null ? "undefined" : `reported share ${(asNum(at(t.negative_control ?? {}, "p_value_control_at_least_strategy")) as number).toFixed(3)} of ${asStr(at(t.negative_control, "draws_defined"))} draws (strategy counted among them)`],
        ["Sample", t.strategy ? `${asStr(at(t.strategy.segment, "sessions"))} sessions, ${asStr(at(m, "samples", "return_observations"))} return observations, ${asStr(at(m, "samples", "rebalances_executed"))} rebalances` : `${asStr(at(m, "ic_count"))} cross-sections (${asStr(at(m, "independent_label_count"))} mechanically non-overlapping labels; residual dependence may remain)`]]} />
      <p className="text-sm text-muted">One number from one window of an invented market, next to the interval and the sample that qualify it. It was chosen among {exp.selection?.trials_total ?? "several"} configurations; the walk-forward tab shows the adjustment for that.</p>
      {available(at(m, pm)) === null && <p className="text-sm">The headline is not defined for this window; its reason is shown above.</p>}
    </Section>}
    <Section id="ov-claims" title="What this does and does not say">
      <p data-testid="claims-sentence" className="break-words text-sm">{CLAIM_SENTENCE}</p>
      <ul className="list-disc space-y-1 pl-5 text-sm">{Object.entries(exp.claims).map(([k, val]) => <li key={k}>{words(k)}: {val ? "claimed" : "not claimed"}</li>)}</ul>
      <h3 className="text-base font-medium">Limitations</h3>
      <ul className="list-disc space-y-1 pl-5 text-sm text-muted">{exp.limitations.map((l, i) => <li key={i} className="break-words">{l}</li>)}</ul>
    </Section>
  </div>;
}
