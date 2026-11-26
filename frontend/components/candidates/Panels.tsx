"use client";
import type { Capabilities, Block, Inference, Json, ModelRow, ModelState, ModelView, Study } from "@/lib/candidates/api";
import { Chart, Strip } from "../lab/Charts";
import { Note, btn, primary } from "../lab/ui";
import { Chip, Facts, Hash, KV, Table, asNum, fx, isBlock, pct, textOf, words } from "./ui";

const blk = (v: Json | undefined): Block | null => (isBlock(v) ? v : null);
const list = (v: Json | undefined): Json[] => (Array.isArray(v) ? v : []);
const strs = (v: Json | undefined): string[] => list(v).map(x => String(x));

// ------------------------------------------------------------------------------------------------------------------------- (a) definitions
export function Definitions({ study }: { study: Study }) {
  const s = study.spec, t = blk(s.target), c = blk(s.cohort), r = blk(s.rebalance), f = blk(s.features), b = blk(s.baseline), a = blk(s.adoption), sp = blk(s.split_plan), u = blk(s.uncertainty), n = blk(s.negative_control);
  const cands = list(s.candidates).filter(isBlock);
  return <div className="space-y-4">
    <Note>Registered BEFORE any fitting and frozen when the study is locked. Words below describe associations between factor ranks and later returns; they are descriptive, shadow-only and make no claim of predictive value.</Note>
    <section aria-labelledby="def-hyp" className="space-y-2"><h3 id="def-hyp" className="text-lg font-semibold">Preregistered hypothesis</h3>
      <KV rows={[["Title", textOf(s.title)], ["Research family", textOf(s.research_family)], ["Hypothesis", textOf(s.hypothesis)], ["Null hypothesis", textOf(s.null_hypothesis)], ["Archive as of", textOf(s.archive_as_of)], ["Universe / benchmark", `${textOf(s.universe_id)} / ${textOf(s.benchmark_id)}`]]} /></section>
    <section aria-labelledby="def-target" className="space-y-2"><h3 id="def-target" className="text-lg font-semibold">Target, horizon and baseline</h3>
      <KV rows={[["Target", words(textOf(t?.kind))], ["Horizon (sessions)", textOf(t?.horizon_sessions)], ["Entry", words(textOf(t?.entry))], ["Score cutoff (minutes after close)", textOf(t?.signal_cutoff_minutes_after_close)],
        ["Deterministic baseline", words(textOf(b?.deterministic))], ["Legacy comparator", `${words(textOf(b?.legacy))} (${textOf(b?.saved_method_id)})`], ["Search budget (configurations)", `${textOf(s.search_budget)} registered, ${study.manifest ? list(study.manifest.trials).length : "not yet locked"} enumerated`], ["Uncertainty domain", textOf(u?.domain)]]} /></section>
    <section aria-labelledby="def-cand" className="space-y-2"><h3 id="def-cand" className="text-lg font-semibold">Candidate definitions</h3>
      <Table label="Candidate definition table" head={["Candidate", "Method", "Ridge alphas", "Volatility lookbacks", "Event lookback"]} min={560} rows={cands.map(x => [textOf(x.candidate_id), words(textOf(x.method)), strs(x.ridge_alphas).join(", ") || "none", strs(x.vol_lookbacks).join(", ") || "none", textOf(x.event_lookback_sessions)])} />
      <p className="text-sm">Features: {strs(f?.names).join(", ")} · clip constant {textOf(f?.clip_c)} · missing policy {words(textOf(f?.missing_policy))} · maximum pairwise |ρ| {textOf(f?.max_pairwise_abs_corr)}</p></section>
    <section aria-labelledby="def-rule" className="space-y-2"><h3 id="def-rule" className="text-lg font-semibold">Adoption rule, cohort, rebalance and split plan</h3>
      <KV rows={[["Cohort", `${words(textOf(c?.sector_policy))}, minimum size ${textOf(c?.min_cohort_size)}`], ["Rebalance", `every ${textOf(r?.every_n_sessions)} sessions, ${textOf(r?.start_date)} to ${textOf(r?.end_date)}`],
        ["Split plan", `${words(textOf(sp?.mode))}: train ${textOf(sp?.train_sessions)}, validation ${textOf(sp?.validation_sessions)}, step ${textOf(sp?.step_sessions)}, embargo ${textOf(sp?.embargo_sessions)}, test ${textOf(sp?.test_sessions)} sessions`],
        ["Controls", `${textOf(n?.draws)} draws, seed ${textOf(n?.seed)}`], ["Optional capabilities", strs(s.optional_capabilities).join(", ") || "none requested"]]} />
      <h4 className="font-medium">Adoption rule</h4><Facts value={a} label="Adoption rule" />
      <details><summary className="min-h-11 cursor-pointer py-2 text-sm">Drift limits and sensitivity settings</summary><Facts value={{ drift_limits: s.drift_limits, sensitivity: s.sensitivity }} label="Drift and sensitivity" /></details></section>
  </div>;
}

// ------------------------------------------------------------------------------------------------------------------------- (c) comparison
const SCORERS: [string, string][] = [["candidate", "Candidate (selected)"], ["baseline", "Deterministic baseline"], ["legacy_v1", "legacy_v1 (saved generations)"], ["candidate_on_legacy_rows", "Candidate on legacy rows"]];
export function Comparison({ study }: { study: Study }) {
  const test = study.test, m = blk(test?.metrics);
  if (!test || !m) return <p className="rounded border border-border p-3 text-sm" data-testid="comparison-empty">NOT_EVALUATED: the single locked test has not run, so there is no comparison to show.{study.selection && study.selection.selected === null ? " The study ended at selection." : ""}</p>;
  const rows = SCORERS.map(([k, label]) => ({ k, label, d: blk(m[k]) }));
  const state = (d: Block | null, key: string) => (d ? words(textOf(blk(d[key])?.state)) : "not available");
  const cand = rows[0].d, controls = blk(test.controls) ?? {}, sel = blk(study.selection?.selection_null);
  const present = rows.filter(r => r.d);
  return <div className="space-y-5">
    <p className="text-sm">Different quantities, not one score: rank information coefficient (IC) is a rank association; spread, turnover and the assumed-cost spread are descriptive and not an executable return. Calibration and precision/recall are NOT_APPLICABLE (no probability model, no binary target).</p>
    <Table label="Candidate, baseline and legacy_v1 comparison" min={900} head={["Scorer", "Mean IC", "Effective dates", "Rank stability", "Mean turnover", "Net spread (assumed cost)", "Top-fraction spread (gross)", "Coverage", "Top-fraction vs benchmark", "Calibration", "Precision / recall"]}
      rows={rows.map(({ label, d }) => d ? [label, fx(d.mean_ic), textOf(d.effective_dates), fx(d.rank_stability), fx(d.mean_turnover), fx(d.top_spread_net_assumed_cost, 5), fx(d.top_spread_gross, 5), pct(d.coverage), fx(d.top_vs_benchmark, 5), state(d, "calibration"), state(d, "precision_recall")]
        : [label, "NOT_AVAILABLE", "", "", "", "", "", "", "", "", ""])} />
    <p className="text-xs text-muted">{textOf(cand?.cost_basis)}. legacy_v1 uses saved generations on a non-point-in-time basis; the comparison is labelled accordingly.</p>
    <div className="grid min-w-0 gap-5 lg:grid-cols-2">
      <Chart title="Mean rank IC by scorer" summary="Bars compare the mean rank information coefficient of each scorer; the table above holds the same numbers." labels={present.map(r => r.label)} series={[{ name: "Mean IC", values: present.map(r => asNum(r.d?.mean_ic) ?? null) }]} bars zero fmt={v => v.toFixed(3)} />
      <Chart title="Net top-fraction spread after assumed cost" summary="Bars compare the gross-minus-assumed-cost top-fraction spread of each scorer." labels={present.map(r => r.label)} series={[{ name: "Net spread", values: present.map(r => asNum(r.d?.top_spread_net_assumed_cost) ?? null) }]} bars zero fmt={v => v.toFixed(4)} />
    </div>
    <section aria-labelledby="cmp-controls" className="space-y-3"><h3 id="cmp-controls" className="text-lg font-semibold">Negative controls and selection null</h3>
      <Table label="Negative controls" head={["Control (all gating)", "State", "Draws", "Minimum", "Median", "Maximum", "Candidate mean IC"]} min={720}
        rows={["label_permutation", "random_score", "time_shift"].map(k => { const c = blk(controls[k]), v = list(c?.values).map(Number).filter(Number.isFinite).sort((a, b) => a - b); return [words(k), words(textOf(c?.state)), textOf(c?.draws), fx(v[0]), fx(v[Math.floor(v.length / 2)]), fx(v[v.length - 1]), fx(cand?.mean_ic)]; })} />
      {(() => { const ts = blk(controls.time_shift); return ts ? <p className="text-sm" data-testid="time-shift-note">Time-shift control (gating): guard {textOf(ts.guard)} dates, {textOf(ts.distinct_lags)} distinct lags, score persistence {textOf(ts.score_persistence_dates)} dates. A candidate must exceed its preregistered quantile in all three controls.</p> : null; })()}
      <div className="grid min-w-0 gap-4 lg:grid-cols-2">{["label_permutation", "random_score"].map(k => { const c = blk(controls[k]); return <Strip key={k} title={`${words(k)} draws versus the candidate mean IC`} strategy={asNum(cand?.mean_ic)} draws={list(c?.values).map(Number).filter(Number.isFinite)} fmt={v => v.toFixed(3)} />; })}</div>
      {sel ? <p className="text-sm" data-testid="selection-null">Selection null ({words(textOf(sel.null))}): {textOf(sel.trials)} trials, {textOf(sel.draws)} draws, threshold {fx(sel.threshold)} at preregistered quantile {textOf(sel.quantile)} over {textOf(sel.dates)} dates. A prefilter on validation only; the gate is the set of locked-test controls above. Not a significance test.</p> : <p className="text-sm">Selection null: not available.</p>}
    </section>
  </div>;
}

// ------------------------------------------------------------------------------------------------------------------------- (d) trials
export function Trials({ study }: { study: Study }) {
  const sel = study.selection, mt = blk(sel?.multiple_testing);
  if (!study.trials.length) return <p className="rounded border border-border p-3 text-sm" data-testid="trials-empty">NOT_EVALUATED: no search has run, so there is no trial history. Every attempted configuration, including failures, is listed here once the search completes.</p>;
  const failed = study.trials.filter(t => t.status !== "COMPLETED").length;
  return <div className="space-y-4">
    <p className="text-sm">{study.trials.length} configurations attempted ({failed} failed). Failed and unselected configurations stay visible; the best validation score is not the evidence.</p>
    <Table label="Trial history" min={880} head={["Trial", "Candidate", "Method", "Parameters", "Status", "Validation IC", "Baseline IC", "Fold IC (candidate / baseline)", "Reason"]}
      rows={study.trials.map(t => [textOf(t.trial_id), textOf(t.candidate_id), words(textOf(t.method)), Object.entries(blk(t.params) ?? {}).map(([k, v]) => `${k}=${textOf(v)}`).join(", ") || "none", <Chip key="s" tone={t.status === "COMPLETED" ? "plain" : "bad"}>{words(textOf(t.status))}</Chip>, fx(t.validation_score), fx(t.baseline_validation_score),
        list(t.fold_ic).filter(isBlock).map(f => `${textOf(f.fold_id)}: ${fx(f.candidate_ic, 3)} / ${fx(f.baseline_ic, 3)}`).join("; ") || "none", t.reason ? words(textOf(t.reason)) : "none"])} />
    <Chart title="Validation IC by configuration" summary="Bars show each configuration's mean validation rank IC next to its deterministic baseline; failed configurations have no bar." labels={study.trials.map(t => textOf(t.trial_id))} series={[{ name: "Candidate validation IC", values: study.trials.map(t => asNum(t.validation_score)) }]} bars zero fmt={v => v.toFixed(3)} />
    <section aria-labelledby="mt" className="space-y-2"><h3 id="mt" className="text-lg font-semibold">Multiple-testing disclosure</h3>
      <p className="rounded border border-warn p-3 text-sm font-semibold" data-testid="multiple-testing">UNVERIFIED: no p-value or CI. Overlapping labels and dependent cross-sections mean no inference is asserted.</p>
      {mt ? <KV rows={[["State", words(textOf(mt.state))], ["Family size", textOf(mt.family_size)], ["Registered search budget", textOf(mt.registered_search_budget)], ["Reason", words(textOf(mt.reason))], ["Method", textOf(mt.method)]]} /> : <p className="text-sm">Selection has not run.</p>}
      {sel && <KV rows={[["Outcome", words(textOf(sel.outcome))], ["Selected configuration", textOf(blk(sel.selected)?.trial_id ?? "none")]]} />}</section>
  </div>;
}

// ------------------------------------------------------------------------------------------------------------------------- (e) adoption
const ADOPTION_TEXT: Record<string, string> = {
  NOT_EVALUATED: "No adoption verdict yet. The study has not reached the single locked test.",
  REJECTED: "At least one preregistered clause failed, so the candidate is rejected and is not eligible for shadow monitoring.",
  BLOCKED: "A required comparator or sample was unavailable, so no verdict can be reached. The candidate is not eligible for shadow monitoring.",
  UNVERIFIED_SHADOW_ONLY: "Controlled synthetic observation mechanics only, under a fixture-author stable-direction assertion. The sample does not validate that assertion, baseline superiority or predictive value.",
};
export function Adoption({ study }: { study: Study }) {
  const adoption = blk(study.test?.adoption), sel = study.selection;
  const passed = strs(adoption?.passed), failed = adoption ? strs(adoption.failed) : strs(sel?.reasons), blocked = strs(adoption?.blocked);
  const promotion = blk(study.promotion) ?? {};
  const requested = blk(study.spec.adoption), assertion = blk(blk(study.test?.controls)?.domain_attestation);
  const list3: [string, string[], string][] = [["Passed", passed, "No clause passed."], ["Failed", failed, "No clause failed."], ["Blocked", blocked, "Nothing is blocked."]];
  return <div className="space-y-4">
    <p className="inline-block rounded border-2 border-border-strong px-3 py-2 text-lg font-semibold" data-testid="adoption-state">{words(study.adoption_state)}</p>
    <p className="text-sm">{ADOPTION_TEXT[study.adoption_state]}</p>
    <p className="text-sm" data-testid="directional-domain">Directional admission defaults to UNVERIFIED and BLOCKED. Random sign regimes cannot be distinguished from stable skill using a single window. Controlled synthetic observations need a matching generator assertion in the locked dataset manifest. Missing drift or regime evidence is never a pass.</p>
    <KV rows={[["Requested domain", textOf(requested?.observation_domain)], ["Generator assertion", words(textOf(assertion?.state))], ["Assertion limitation", textOf(assertion?.limitation)]]} />
    {blocked.includes("DIRECTIONAL_DOMAIN_ATTESTATION_MISMATCH") && <p role="status">The dataset manifest has no matching generator assertion. Nothing was admitted.</p>}
    {blocked.includes("DIRECTIONAL_DOMAIN_UNVERIFIED") && <p role="status">The directional process is unknown. Descriptive results do not authorize model admission.</p>}
    {study.test && <KV rows={[["Observation domain", textOf(study.test.association_domain)], ["Decision policy", textOf(study.test.decision_policy)], ["Scope", textOf(study.test.scope)]]} />}
    {sel && sel.selected === null && <p className="text-sm">Ended at selection: {words(textOf(sel.outcome))}. The locked test was never opened.</p>}
    {typeof adoption?.note === "string" && <p className="text-sm">{adoption.note}</p>}
    <div className="grid min-w-0 gap-4 md:grid-cols-3">{list3.map(([t, items, none]) => <section key={t} aria-label={`${t} clauses`} className="min-w-0 rounded border border-border p-3"><h3 className="font-medium">{t} ({items.length})</h3>
      {items.length ? <ul className="list-disc space-y-1 pl-4 text-sm">{items.map(i => <li key={i} className="break-words">{words(i)}</li>)}</ul> : <p className="text-sm">{none}</p>}</section>)}</div>
    <p className="rounded border-2 border-warn p-3 text-sm font-semibold text-warn" data-testid="promotion-blocked">Promotion BLOCKED. {strs(promotion.reasons).map(words).join("; ")}.</p>
  </div>;
}

// ------------------------------------------------------------------------------------------------------------------------- (f) provenance
export function Provenance({ study, model }: { study: Study; model: ModelView | null }) {
  const m = study.manifest, id = model?.identity, fp = blk(m?.fingerprint), datasets = list(fp?.datasets).filter(isBlock);
  if (!m) return <p className="rounded border border-border p-3 text-sm" data-testid="provenance-empty">{study.validity.status === "INVALIDATED" ? "Withheld: the study is INVALIDATED." : "NOT_EVALUATED: the manifest is created when the study is locked."}</p>;
  const modes: Record<string, number> = {}; for (const d of datasets) modes[textOf(d.rights_mode)] = (modes[textOf(d.rights_mode)] ?? 0) + 1;
  const rows: [string, React.ReactNode][] = [["Artifact hash", <Hash key="a" value={id?.artifact_hash ?? study.selection?.artifact_hash} />], ["Specification hash", <Hash key="s" value={m.spec_hash} />], ["Lock manifest hash", <Hash key="l" value={m.manifest_hash} />],
    ["Dataset digest", <Hash key="d" value={fp?.digest} />], ["Code hash", <Hash key="c" value={m.code_hash} />], ["Parameter hash", <Hash key="p" value={id?.parameter_hash} />],
    ["Factor versions", `${textOf(blk(m.frozen_factor_versions)?.factor_set)}: ${strs(blk(m.frozen_factor_versions)?.features).join(", ")}`], ["Rights modes", Object.entries(modes).map(([k, v]) => `${k} × ${v}`).join(", ") || "not available"],
    ["Locked test window", `${textOf(blk(m.test_window)?.first)} to ${textOf(blk(m.test_window)?.last)} (${words(textOf(blk(m.test_window)?.status))})`], ["Validity", `${words(study.validity.status)}${study.validity.reasons.length ? `: ${study.validity.reasons.map(words).join(", ")}` : ""}`], ["Engine / code versions", `${textOf(m.engine_version)}; ${Object.entries(blk(m.versions) ?? {}).map(([k, v]) => `${k} ${textOf(v)}`).join("; ")}`]];
  return <div className="space-y-4"><KV rows={rows} />
    <details><summary className="min-h-11 cursor-pointer py-2 text-sm">Chronological plan, prior test exposure and runtime</summary><Facts value={{ plan: m.plan, prior_test_exposure: m.prior_test_exposure, runtime: m.runtime, schedule: m.schedule, research_pool_policy: m.research_pool_policy }} label="Locked plan" /></details>
    <details><summary className="min-h-11 cursor-pointer py-2 text-sm">Datasets bound to this study ({datasets.length})</summary><Table label="Bound datasets" head={["Dataset", "Rights mode"]} rows={datasets.map(d => [textOf(d.dataset_id), textOf(d.rights_mode)])} /></details></div>;
}

// ------------------------------------------------------------------------------------------------------------------------- (g) shadow monitoring
export const MODEL_STATE_TEXT: Record<ModelState, string> = {
  SHADOW_ACTIVE: "Shadow monitoring is active. The model may score a preview; production is unchanged.",
  DISABLED_DRIFT: "Disabled because a preregistered drift limit was breached. It recovers automatically only after the registered number of clean shadow runs.",
  KILLED: "Killed by an operator. Inference and shadow runs are refused until it is restored with a reason.",
  KILLED_GLOBAL: "Killed globally by the server environment. Every model is disabled; it cannot be restored from this page.",
  DISABLED_RIGHTS: "Disabled because source rights or the archive changed since the lock. Restore is refused.",
  DISABLED_INTEGRITY: "Disabled because the sealed artifact failed its integrity check. Restore is refused.",
  DISABLED_METHOD_CHANGED: "Disabled because the evaluation code changed since the lock. Restore is refused.",
};
export function Shadow({ models, model, remaining, selected, onSelect, busy, online, inference, onShadow, onInfer, onKill, onRestore, killRef, restoreRef, study }: { models: ModelRow[]; model: ModelView | null; remaining: number; selected: string; onSelect: (id: string) => void; busy: string; online: boolean; inference: Inference | null; onShadow: () => void; onInfer: () => void; onKill: () => void; onRestore: () => void;
  killRef: React.RefObject<HTMLButtonElement | null>; restoreRef: React.RefObject<HTMLButtonElement | null>; study: Study | null }) {
  const off = !online || !!busy;
  return <div className="space-y-4">
    <p className="text-sm">Shadow monitoring replays a selected candidate against saved production generations to measure coverage and drift. The pinned production method stays <strong>legacy_v1</strong> and is never altered.</p>
    <p className="text-sm">Historical in-sample and locked-test observations are labelled separately and excluded from prospective outcome evidence. Unavailable outcome evidence remains UNVERIFIED. This fixture workflow does not validate live forward performance.</p>
    {study && !study.model_id && <p className="rounded border border-border p-3 text-sm" data-testid="shadow-no-model">The open study has no shadow model: only a candidate with the UNVERIFIED_SHADOW_ONLY verdict is eligible. Current verdict: {words(study.adoption_state)}.</p>}
    {models.length === 0 ? <p className="rounded border border-border p-3 text-sm" data-testid="models-empty">No candidate models exist yet.</p> : <>
      <label className="flex flex-col gap-1 text-sm">Experimental models<select className="min-h-11 max-w-full rounded border border-border bg-surface-2 p-2" value={selected} disabled={!!busy || !online} onChange={e => onSelect(e.target.value)}>
        {models.map(m => <option key={m.model_id} value={m.model_id}>{m.model_id} — {words(m.state)}{m.method ? ` (${words(m.method)})` : ""}</option>)}</select></label></>}
    {model && model.withheld && <div className="space-y-2 rounded border-2 border-warn p-3" data-testid="model-withheld"><p data-testid="model-state" id="cand-model-state" tabIndex={-1} className="text-lg font-semibold">{words(model.state)}</p>
      <p className="text-sm">{MODEL_STATE_TEXT[model.state]}</p><p className="text-sm">Withheld: a live rights, source or method check failed, so no identity, validation or history is shown and no numbers are served. Reasons: {strs(model.live_checks.reasons).map(words).join(", ") || "not stated"}.</p>
      <p className="text-sm" data-testid="inference-withheld">Inference preview is withheld while the state is {words(model.state)}.</p></div>}
    {model && !model.withheld && <>
      <div className="space-y-2 rounded border border-border p-3"><p data-testid="model-state" id="cand-model-state" tabIndex={-1} className="text-lg font-semibold">{words(model.state)}</p><p className="text-sm">{MODEL_STATE_TEXT[model.state]}</p>
        <KV rows={[["Namespace", "EXPERIMENTAL_CANDIDATE"], ["Serves inference", model.serves_inference ? "Yes (shadow preview only)" : "No"], ["Pinned production method", "legacy_v1 (unchanged)"], ["Shadow runs recorded", textOf(model.ops.shadow_runs)], ["Clean runs since breach", textOf(model.ops.clean_runs_since_breach)],
          ["Live checks", `integrity ${model.live_checks.integrity_failed ? "FAILED" : "ok"}, rights ${model.live_checks.rights_blocked ? "BLOCKED" : "ok"}, method ${model.live_checks.method_changed ? "CHANGED" : "ok"}`]]} /></div>
      <div className="flex flex-wrap gap-3">
        <button type="button" className={primary} disabled={off} onClick={onShadow}>Run shadow monitoring</button>
        <button type="button" className={btn} disabled={off || model.state === "KILLED_GLOBAL" || model.state === "KILLED"} ref={killRef} onClick={onKill}>Kill model</button>
        <button type="button" className={btn} disabled={off || model.state !== "KILLED"} ref={restoreRef} onClick={onRestore}>Restore model</button>
        <button type="button" className={btn} disabled={off || model.state !== "SHADOW_ACTIVE"} onClick={onInfer}>Preview latest-session scores</button></div>
      {model.state !== "SHADOW_ACTIVE" && <p className="text-sm" data-testid="inference-withheld">Inference preview is withheld while the state is {words(model.state)}.</p>}
      {inference && model.state === "SHADOW_ACTIVE" && <section aria-labelledby="infer-h" className="space-y-2" data-testid="inference-preview"><h3 id="infer-h" className="text-lg font-semibold">Inference preview, session {inference.session}</h3>
        <p className="text-sm">EXPERIMENTAL_NOT_A_RANKING. {inference.scored} listings scored at cutoff {inference.cutoff}; {inference.unscored.length} unscored. Candidate scores are not shown in any production list and are ordered here by listing id only.</p>
        <Table label="Inference preview scores" head={["Listing", "Candidate score"]} rows={[...inference.scores].sort((a, b) => a.listing_id.localeCompare(b.listing_id)).map(s => [s.listing_id, s.candidate_score.toFixed(4)])} />
        <p className="text-xs">Inference hash <Hash value={inference.inference_hash} /></p></section>}
      {remaining > 0 && <p role="status" className="text-sm" data-testid="shadow-remaining">{remaining} generations remaining — run again.</p>}
      <section aria-labelledby="drift-h" className="space-y-2"><h3 id="drift-h" className="text-lg font-semibold">Shadow and drift history</h3>
        {model.shadow_history.length === 0 ? <p className="text-sm" data-testid="shadow-empty">No shadow run has been recorded.</p> :
          <Table label="Shadow run history" head={["Scan run", "Generation session", "Manifest sha256", "Pinned method", "Recorded at", "Coverage", "Breaches"]} min={900} rows={model.shadow_history.map(h => [textOf(h.scan_run_id), textOf(h.generation_session), textOf(h.generation_manifest_sha256), textOf(h.pinned_method_id), textOf(h.at), pct(h.coverage), strs(h.breaches).map(words).join(", ") || "none"])} />}
        <p className="text-xs text-muted">Each shadow run is pinned to the exact scan run, its generation manifest digest and the method (legacy_v1) it was compared with.</p>
        <details><summary className="min-h-11 cursor-pointer py-2 text-sm">Operational event log ({model.events.length})</summary><Table label="Operational events" head={["Kind", "Key", "At"]} rows={model.events.map(e => [words(textOf(e.kind)), textOf(e.key), textOf(e.at)])} /></details></section>
    </>}
  </div>;
}

// ------------------------------------------------------------------------------------------------------------------------- (h) capabilities, (i) methodology
export function CapabilityPanel({ caps }: { caps: Capabilities }) {
  return <div className="space-y-3"><p className="text-sm">The core non-event pipeline needs only the research laboratory and runs without event, relationship or AI inputs. Optional capabilities fail closed.</p>
    <Table label="Capabilities" min={560} head={["Capability", "State", "Requires", "Reasons"]} rows={Object.values(caps.capabilities).map(c => [c.capability, <Chip key="s" tone={c.state === "BLOCKED" ? "warn" : "plain"}>{c.state}</Chip>, c.requires.join(", "), c.reasons.length ? c.reasons.join("; ") : "none"])} /></div>;
}
export function Methodology({ caps, study, repro, trialIds, target, onTarget, onReproduce, onExport, busy, online }: { caps: Capabilities | null; study: Study | null; repro: Block | null; trialIds: string[]; target: string; onTarget: (v: string) => void; onReproduce: () => void; onExport: (f: "json" | "csv") => void; busy: string; online: boolean }) {
  const limits = caps?.limitations ?? study?.limitations ?? [], can = !!study && study.validity.results_visible && !!study.test && online && !busy;
  return <div className="space-y-4">
    <section aria-labelledby="meth-ver" className="space-y-2"><h3 id="meth-ver" className="text-lg font-semibold">Versions</h3>{caps ? <KV rows={Object.entries(caps.versions).map(([k, v]) => [words(k), v])} /> : <p className="text-sm">Versions are unavailable while capabilities are not loaded.</p>}</section>
    <section aria-labelledby="meth-lim" className="space-y-2"><h3 id="meth-lim" className="text-lg font-semibold">Limitations</h3>{limits.length ? <ul className="list-disc space-y-2 pl-5 text-sm">{limits.map((l, i) => <li key={i} className="break-words">{l}</li>)}</ul> : <p className="text-sm">No limitations list is available because the server has not answered.</p>}</section>
    <section aria-labelledby="meth-rep" className="space-y-2"><h3 id="meth-rep" className="text-lg font-semibold">Reproduce and export</h3>
      <div className="flex flex-wrap items-end gap-3"><label className="flex flex-col gap-1 text-sm">Reproduction target<select className="min-h-11 rounded border border-border bg-surface-2 p-2" value={target} onChange={e => onTarget(e.target.value)}><option value="TEST">Locked test</option><option value="ARTIFACT">Sealed artifact refit</option>{trialIds.map(t => <option key={t} value={t}>Trial {t}</option>)}</select></label>
        <button type="button" className={btn} disabled={!can} onClick={onReproduce}>Reproduce</button><button type="button" className={btn} disabled={!can} onClick={() => onExport("json")}>Export JSON</button><button type="button" className={btn} disabled={!can} onClick={() => onExport("csv")}>Export CSV</button></div>
      {!study?.test && <p className="text-sm">Reproduction and export need an evaluated locked test.</p>}
      {repro && <div data-testid="reproduction" className="space-y-1 text-sm"><p>Target {textOf(repro.target)}: {repro.reproducible ? (repro.match ? "reproduced exactly (hashes match)" : "recomputed, HASHES DIFFER") : `not reproducible (${strs(repro.reasons).map(words).join(", ")})`}</p>
        {typeof repro.stored_hash === "string" && <p>Stored hash <Hash value={repro.stored_hash} /></p>}{typeof repro.recomputed_hash === "string" && <p>Recomputed hash <Hash value={repro.recomputed_hash} /></p>}</div>}
      <p className="text-xs text-muted">Exports are watermarked SYNTHETIC_EXAMPLE and experimental. Nothing is stored in this browser.</p></section>
  </div>;
}
