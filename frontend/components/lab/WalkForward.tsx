"use client";
import { getTrials, type Experiment } from "@/lib/lab/api";
import { asNum, asStr, at, dec, fixed, isObj, metric, paramText, plain, words } from "@/lib/lab/format";
import { METRIC_FMT } from "./Performance";
import ReproduceButton from "./Reproduce";
import { Alert, Code, Dl, Note, Region, Section, Th, btn, cell, useLatest } from "./ui";

const p4 = (v: number | null) => (v === null ? "undefined" : v.toFixed(4));
export function WalkForward({ exp, online }: { exp: Experiment; online: boolean }) {
  const m = exp.manifest, sel = exp.selection, fmt = METRIC_FMT[exp.spec.primary_metric] ?? plain;
  const [tr, load] = useLatest<Awaited<ReturnType<typeof getTrials>>>();
  if (exp.results_withheld) return <Section id="wf" title="Walk-forward"><Note>Withheld: these results depend on data whose use is not currently permitted.</Note></Section>;
  if (!m) return <Section id="wf" title="Walk-forward"><p className="text-sm">Lock the manifest to fix the folds and the held-out window. Nothing is searched before that.</p></Section>;
  const rows = sel ? sel.table.map(r => ({ ...r, detail: null as string | null })) : exp.trials.map(t => ({ trial_id: t.trial_id, params: t.params, status: t.status, validation_score: t.validation_score, p_value: null, holm_adjusted_p: null, bh_adjusted_q: null, reason: t.reason, detail: t.detail }));
  const rc = sel ? at(sel.multiple_testing, "reality_check") : undefined, mt = sel?.multiple_testing, st = sel?.stability;
  return <div className="min-w-0 space-y-5">
    <Section id="wf-plan" title="Folds and the held-out window">
      <Note>The configuration was chosen using only the train and validation sessions of each fold. The held-out window ({m.test_window.first} to {m.test_window.last}) was unreachable on the server during the whole search and is evaluated once, after the choice is recorded.</Note>
      <Region label="Walk-forward folds" min={640}><caption className="p-2 text-left">Ranges are positions in the decision schedule ({m.schedule.sessions} decision sessions). Train and validation are separated by an embargo of {m.plan.embargo_sessions} sessions; the largest label purge is {m.plan.purge_max}.</caption>
        <thead><tr><Th>Fold</Th><Th>Train from</Th><Th>Train to</Th><Th>Validation from</Th><Th>Validation to</Th><Th>Embargo</Th></tr></thead>
        <tbody>{m.plan.folds.map(f => <tr key={f.fold_id} className="border-t border-border"><Th scope="row">{f.fold_id}</Th><td className={cell}>{f.train[0]}</td><td className={cell}>{f.train[1]}</td><td className={cell}>{f.validation[0]}</td><td className={cell}>{f.validation[1]}</td><td className={cell}>{m.plan.embargo_sessions}</td></tr>)}
          <tr className="border-t border-border"><Th scope="row">Held-out test</Th><td className={cell} colSpan={2}>{m.test_window.status === "EVALUATED" ? "evaluated once" : exp.test_status === "PREVIOUSLY_EXPOSED_WINDOW" ? "locked, previously exposed" : exp.test_status === "EVALUATED" ? "single use consumed" : "locked, no earlier use recorded"}</td><td className={cell}>{m.plan.test[0]}</td><td className={cell}>{m.plan.test[1]}</td><td className={cell}>—</td></tr></tbody></Region>
    </Section>
    <Section id="wf-trials" title="Configurations tried" hint={sel ? undefined : `${exp.trials_recorded} of ${exp.trials_expected} recorded so far. The selection is made only when every configuration is done.`}>
      {sel && <Dl items={[["Selection rule", sel.rule], ["Metric", words(sel.primary_metric)], ["Configurations tried", <strong key="n" data-testid="configs-tried">{sel.trials_total} ({sel.trials_completed} completed, {sel.trials_failed} failed, {sel.trials_rejected} rejected)</strong>], ["Experiments in this family", String(sel.family_experiments)],
        ["Selected", sel.selected ? <span key="s"><Code>{sel.selected.trial_id}</Code> ({paramText(sel.selected.params)}), mean validation score {sel.selected.validation_score === null ? "undefined" : fmt(sel.selected.validation_score)}</span> : `none — ${words(sel.reason)}`]]} />}
      <Region label="Configurations" min={1000}><thead><tr><Th>Configuration</Th><Th>Parameters</Th><Th>Status</Th><Th>Reason</Th><Th>Mean validation score</Th><Th>p-value</Th><Th>Holm-adjusted p</Th><Th>Benjamini-Yekutieli q</Th><Th>Reproduce</Th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.trial_id} className="border-t border-border"><Th scope="row"><Code>{r.trial_id}</Code></Th><td className={cell}>{paramText(r.params)}</td><td className={cell}>{r.status}</td><td className={`${cell} break-words`}>{r.reason ? words(r.reason) : "—"}{r.detail ? ` (${r.detail})` : ""}</td>
          <td className={cell}>{r.status === "COMPLETED" ? (r.validation_score === null ? "undefined (a fold had no defined value)" : fmt(r.validation_score)) : "not scored"}</td><td className={cell}>{r.status === "COMPLETED" ? p4(r.p_value) : "—"}</td><td className={cell}>{r.status === "COMPLETED" ? p4(r.holm_adjusted_p) : "—"}</td><td className={cell}>{r.status === "COMPLETED" ? p4(r.bh_adjusted_q) : "—"}</td>
          <td className={cell}>{r.status === "COMPLETED" && exp.manifest ? <ReproduceButton id={exp.experiment_id} target={r.trial_id} label={`Reproduce ${r.trial_id}`} online={online} /> : "—"}</td></tr>)}</tbody></Region>
      {rows.length === 0 && <p className="text-sm">No configuration has been run. Use “Run search” in the workflow.</p>}
    </Section>
    {sel && mt && <Section id="wf-multi" title="Selection bias and multiple testing">
      <Dl items={[["p-value definition", asStr(at(mt, "pvalue_definition"))], ["Family size", asStr(at(mt, "family_size"))], ["Holm", asStr(at(mt, "holm"))], ["Benjamini-Yekutieli", asStr(at(mt, "benjamini_hochberg"))], ["Selected configuration", `p ${p4(asNum(at(mt, "selected_p")) ?? null)}; Holm ${p4(asNum(at(mt, "selected_holm_p")) ?? null)}; BH q ${p4(asNum(at(mt, "selected_bh_q")) ?? null)}`],
        ["White's Reality Check", <span key="r" data-testid="reality-check">{isObj(rc) ? `${metric(rc, fixed(4), "p_value")}; statistic ${dec(at(rc, "statistic"), 5)}; n ${asStr(at(rc, "n"))}; ${asStr(at(rc, "resamples"))} resamples; block ${asStr(at(rc, "block_length"))}; ${asStr(at(rc, "candidates_compared"))} of ${asStr(at(rc, "candidates_scored"))} candidates compared${at(rc, "restriction") ? `; ${words(asStr(at(rc, "restriction")))}` : ""}${at(rc, "overlap_caveat") ? `; ${asStr(at(rc, "overlap_caveat"))}` : ""}` : "not computed"}</span>],
        ["Reality Check candidate", isObj(rc) ? <span key="e" data-testid="rc-candidate">evaluated {asStr(at(rc, "evaluated_candidate"))}; best mean candidate {asStr(at(rc, "best_mean_candidate"))}; the selected configuration {at(rc, "selected_is_best_mean_candidate") === true ? "is" : "is NOT"} the best-mean candidate. {asStr(at(rc, "note"))}</span> : "—"]]} />
      <p className="text-sm text-muted">Choosing the best of {sel.trials_total} configurations inflates its apparent result. These adjustments reduce but do not remove that.</p>
    </Section>}
    {sel && <Section id="wf-nested" title="Nested check and stability">
      <Region label="Train-selected validation" min={560}><caption className="p-2 text-left">In each fold, the configuration with the best TRAIN result, scored on that fold’s validation window. Mean: {sel.nested_mean_validation === null ? "undefined" : fmt(sel.nested_mean_validation)}.</caption>
        <thead><tr><Th>Fold</Th><Th>Chosen on train</Th><Th>Train value</Th><Th>Validation value</Th></tr></thead>
        <tbody>{sel.nested_train_selected_validation.map((n, i) => <tr key={i} className="border-t border-border"><Th scope="row">{asStr(n.fold_id)}</Th><td className={cell}><Code>{asStr(n.chosen_on_train)}</Code></td><td className={cell}>{asNum(n.train_value) === null ? "undefined" : fmt(asNum(n.train_value) as number)}</td><td className={cell}>{asNum(n.validation_value) === null ? "undefined" : fmt(asNum(n.validation_value) as number)}</td></tr>)}</tbody></Region>
      <Dl items={[["Stability", isObj(st) && asStr(st.state) === "AVAILABLE" ? `fold ranks ${JSON.stringify(st.fold_ranks)} among ${asStr(st.candidates)} candidates; in the top quartile in ${asStr(st.folds_in_top_quartile)} folds; fold-to-fold standard deviation ${dec(st.fold_value_std, 4)}; selected minus median candidate ${dec(st.selected_minus_median_candidate, 4)}` : words(asStr(at(st, "state")))]]} />
    </Section>}
    {sel && <Section id="wf-folds" title="Per-fold results of every configuration" hint="The train and validation score of each configuration in each fold, loaded on request.">
      <button type="button" className={btn} disabled={!online || tr.phase === "loading"} onClick={() => void load(s => getTrials(exp.experiment_id, s))}>{tr.phase === "loading" ? "Loading…" : "Load per-fold results"}</button>
      <Alert>{tr.phase === "error" ? tr.error?.text : ""}</Alert>
      {tr.data && <Region label="Per-fold results" min={760}><thead><tr><Th>Configuration</Th><Th>Fold</Th><Th>Train {words(exp.spec.primary_metric)}</Th><Th>Validation {words(exp.spec.primary_metric)}</Th><Th>Validation sessions</Th></tr></thead>
        <tbody>{tr.data.trials.flatMap(t => t.folds.map(f => <tr key={`${t.trial_id}${f.fold_id}`} className="border-t border-border"><Th scope="row"><Code>{t.trial_id}</Code></Th><td className={cell}>{f.fold_id}</td><td className={cell}>{asNum(f.train.primary) === null ? "undefined" : fmt(asNum(f.train.primary) as number)}</td><td className={cell}>{asNum(f.validation.primary) === null ? "undefined" : fmt(asNum(f.validation.primary) as number)}</td><td className={cell}>{asStr(at(f.validation, "segment", "sessions"))}</td></tr>))}</tbody></Region>}
      
    </Section>}
  </div>;
}
