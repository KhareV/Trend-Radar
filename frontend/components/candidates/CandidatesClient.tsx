"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "@/lib/candidates/api";
import { buildSpec, defaultForm, formProblems, FACTORS, type Form } from "@/lib/candidates/spec";
import { saveBlob } from "@/lib/lab/download";
import { FAILURE, Alert, Live, Section, btn, failure, field, primary } from "../lab/ui";
import { Diagnostics } from "./Diagnostics";
import { Adoption, CapabilityPanel, Comparison, Definitions, Methodology, Provenance, Shadow, Trials } from "./Panels";
import { Banner, Chip, ConfirmDialog, Tabs, words } from "./ui";

const CODE_TEXT: Record<string, string> = {
  CANDIDATE_MODELS_DISABLED: "Candidate models are not enabled on this server.", CANDIDATES_BUSY: "The candidate engine is busy with other runs. Nothing was started; try again shortly.",
  OPTIONAL_CAPABILITY_BLOCKED: "An optional capability was requested but is blocked.", RIGHTS_BLOCKED: "Source rights block this action. Restricted results are withheld.", RIGHTS_OR_INPUTS_CHANGED: "Rights or inputs changed. Reload the server state; results are withheld.",
  STUDY_INVALIDATED: "The study is invalidated. Results and exports are withheld.", EXPORT_REFUSED: "Export refused: rights or study validity are insufficient.", MODEL_NOT_KILLED: "That model is not killed, so there is nothing to restore.",
  RESTORE_REFUSED_LIVE_CHECK_FAILED: "Restore refused: a live integrity, rights or method check is failing.", NO_VALID_CANDIDATE: "No candidate passed selection, so the locked test cannot be opened.",
  OOS_WINDOW_PREVIOUSLY_EXPOSED: "This held-out period was already consumed. It cannot be tested again through another study.", RESEARCH_SPLIT_CONFLICT: "This split overlaps another study's reserved window.",
  CANDIDATE_OPS_UNCONFIGURED: "Model operations storage is not configured on this server.", CANDIDATE_OPS_UNAVAILABLE: "Model operations storage is unavailable.", CANDIDATE_INPUTS_UNAVAILABLE: "Candidate inputs are unavailable.",
  INPUTS_CHANGED_SINCE_REGISTRATION: "Inputs changed since registration. Register a new immutable study.", TOO_FEW_SESSIONS: "The archive has too few sessions for the registered split.", TOO_FEW_REBALANCES_IN_SEGMENT: "A split segment holds too few rebalance dates.",
  SESSION_NOT_IN_STUDY_CALENDAR: "That session is not in the study calendar.", TEST_NOT_COMPLETED: "The locked test has not run yet.", TRIAL_NOT_FOUND: "That trial does not exist.", FAILED_TRIAL_NOT_REPRODUCIBLE: "A failed trial cannot be reproduced.",
};
function describe(e: unknown): { phase: api.Phase; text: string } {
  const f = failure(e), code = f.code;
  const extra = code ? (CODE_TEXT[code] ?? (code.startsWith("MODEL_DISABLED_") ? `The model is disabled (${words(code.slice(15))}).` : "")) : "";
  const base = (e && typeof e === "object" && "kind" in e && typeof (e as { kind: unknown }).kind === "string" ? FAILURE[(e as { kind: string }).kind] : undefined) ?? f.text;
  return { phase: api.phaseOfError(e), text: extra ? (f.kind === "DISABLED" || f.kind === "CONFLICT" || f.kind === "REJECTED" || f.kind === "BUSY" ? extra : `${base} ${extra}`) : base };
}
interface Remote<T> { phase: api.Phase; data: T | null; error: string }
function useRemote<T>(): [Remote<T>, (loader: (s: AbortSignal) => Promise<T>, phase?: (d: T) => api.Phase) => Promise<T | null>, () => void, (d: T | null) => void] {
  const [state, setState] = useState<Remote<T>>({ phase: "loading", data: null, error: "" });
  const guard = useRef(api.createRequestGuard());
  useEffect(() => { const g = guard.current; return () => g.cancel(); }, []);
  const run = useCallback(async (loader: (s: AbortSignal) => Promise<T>, phase?: (d: T) => api.Phase) => {
    const req = guard.current.begin();
    setState(p => ({ ...p, phase: "loading", error: "" }));
    try { const data = await loader(req.signal); if (!guard.current.isCurrent(req.id)) return null; setState({ phase: phase ? phase(data) : "ok", data, error: "" }); return data; }
    catch (e) { if (!guard.current.isCurrent(req.id) || req.signal.aborted) return null; const d = describe(e); setState(p => ({ phase: d.phase, data: p.data, error: d.text })); return null; }   // keeps the last good data, flagged stale by the phase
  }, []);
  const clear = useCallback(() => { guard.current.cancel(); setState({ phase: "ok", data: null, error: "" }); }, []);
  const set = useCallback((d: T | null) => setState({ phase: "ok", data: d, error: "" }), []);
  return [state, run, clear, set];
}
const TABS = [{ id: "definitions", label: "Definitions" }, { id: "diagnostics", label: "Diagnostics" }, { id: "comparison", label: "Comparison" }, { id: "trials", label: "Trials" }, { id: "adoption", label: "Adoption" },
  { id: "provenance", label: "Provenance" }, { id: "shadow", label: "Shadow monitoring" }, { id: "capabilities", label: "Capabilities" }, { id: "methodology", label: "Methodology" }];
const RESULT_TABS = new Set(["diagnostics", "comparison", "trials", "adoption", "provenance"]);
const STEP_TEXT: Record<string, string> = { REGISTERED: "Next: lock the specification.", LOCKED: "Next: run the walk-forward search.", SELECTED_TEST_PENDING: "Next: run the single-use locked test.", TEST_RESERVED: "The locked test was started and cannot be run again.", TEST_EVALUATED: "Complete. Reproduce or export below.",
  REJECTED_AT_SELECTION: "The candidate was rejected at selection; the locked test stays unopened.", BLOCKED_AT_SELECTION: "Selection was blocked; the locked test stays unopened." };

export default function CandidatesClient() {
  const [caps, loadCaps] = useRemote<api.Capabilities>(), [items, loadItems, clearItems] = useRemote<api.StudyRow[]>(), [models, loadModels, clearModels] = useRemote<api.ModelRow[]>(), [model, loadModel, clearModel] = useRemote<api.ModelView>();
  const [study, setStudy] = useState<api.Study | null>(null), [fresh, setFresh] = useState(true), [tab, setTab] = useState("definitions"), [open, setOpen] = useState("");
  const [busy, setBusy] = useState(""), [message, setMessage] = useState(""), [error, setError] = useState(""), [online, setOnline] = useState(true), [repro, setRepro] = useState<api.Block | null>(null), [target, setTarget] = useState("TEST");
  const [numberDrafts, setNumberDrafts] = useState<Partial<Record<keyof Form, string>>>({});
  const [remaining, setRemaining] = useState(0), [inference, setInference] = useState<api.Inference | null>(null), [form, setForm] = useState<Form | null>(null), [dialog, setDialog] = useState<"" | "test" | "kill" | "restore">("");
  const guard = useRef(api.createRequestGuard()), testRef = useRef<HTMLButtonElement>(null), killRef = useRef<HTMLButtonElement>(null), restoreRef = useRef<HTMLButtonElement>(null), formInit = useRef(false), studyRef = useRef<api.Study | null>(null);
  useEffect(() => { studyRef.current = study; }, [study]);
  useEffect(() => { const g = guard.current; const upd = () => { setOnline(navigator.onLine); setFresh(false); }; upd(); window.addEventListener("online", upd); window.addEventListener("offline", upd); return () => { g.cancel(); window.removeEventListener("online", upd); window.removeEventListener("offline", upd); }; }, []);

  /** Sequential reads: the server grants two worker slots, so the page never issues parallel requests. */
  const refresh = useCallback(async () => {
    setFresh(false);
    const c = await loadCaps(s => api.getCapabilities(s));
    if (!c) { guard.current.cancel(); setBusy(""); setStudy(null); setOpen(""); studyRef.current = null; clearItems(); clearModels(); clearModel(); setInference(null); return; }
    const rows = await loadItems(s => api.listStudies(s), api.phaseOfList);
    const mods = await loadModels(s => api.listModels(s), api.phaseOfList);
    const current = studyRef.current;
    if (current && rows) { try { const truth = await api.getStudy(current.study_id); if (studyRef.current?.study_id === truth.study_id) { setStudy(truth); setFresh(true); } } catch (e) { setError(describe(e).text); } }   // a reload never overwrites a study opened meanwhile
    return mods;
  }, [loadCaps, loadItems, loadModels, clearItems, clearModels, clearModel]);
  useEffect(() => { if (!online) return; const t = setTimeout(() => { void refresh(); }, 0); return () => clearTimeout(t); }, [online, refresh]);
  useEffect(() => { const d = caps.data?.defaults ?? null; if (d && !formInit.current) { formInit.current = true; setForm(defaultForm(d)); } }, [caps.data]);
  const modelId = study?.model_id ?? "";
  const liveModel = model.data && model.data.model_id === modelId ? model.data : null;      // never show a previously opened study's model next to this study's actions
  useEffect(() => { if (modelId) void loadModel(s => api.getModel(modelId, s)); else clearModel(); setInference(null); }, [modelId, loadModel, clearModel]);

  const focusFlow = () => setTimeout(() => document.getElementById("cand-flow-h")?.focus(), 0);
  async function act(name: string, fn: (s: AbortSignal) => Promise<api.Study>) {
    const req = guard.current.begin(); setBusy(name); setError(""); setMessage(""); setRepro(null);
    try { const out = await fn(req.signal); if (!guard.current.isCurrent(req.id)) return; setStudy(out); setFresh(true); setOpen(out.study_id); setMessage(`${words(name)} completed. Server state: ${words(out.state)}.`); await loadItems(s => api.listStudies(s), api.phaseOfList); if (out.model_id) await loadModels(s => api.listModels(s), api.phaseOfList); }
    catch (e) { if (!guard.current.isCurrent(req.id) || req.signal.aborted) return; setError(`${describe(e).text} Check the server state before retrying.`); setFresh(false); const cur = studyRef.current; if (cur && name !== "register") { try { const truth = await api.getStudy(cur.study_id, req.signal); if (guard.current.isCurrent(req.id) && studyRef.current?.study_id === truth.study_id) { setStudy(truth); setFresh(true); } } catch { /* the study stays marked stale */ } } }
    finally { if (guard.current.isCurrent(req.id)) { setBusy(""); focusFlow(); } }
  }
  async function openStudy(sid: string) { setOpen(sid); const req = guard.current.begin(); if (!sid) { setStudy(null); setBusy(""); return; } setBusy("open"); setError(""); setRepro(null);
    try { const s = await api.getStudy(sid, req.signal); if (guard.current.isCurrent(req.id)) { setStudy(s); setFresh(true); setMessage(`Opened study. Server state: ${words(s.state)}.`); } } catch (e) { if (guard.current.isCurrent(req.id) && !req.signal.aborted) setError(describe(e).text); } finally { if (guard.current.isCurrent(req.id)) setBusy(""); } }
  async function output(kind: "json" | "csv" | "reproduce") {
    if (!study) return; const req = guard.current.begin(); setBusy(kind); setError("");
    try { if (kind === "reproduce") { const r = await api.reproduce(study.study_id, target, req.signal); if (guard.current.isCurrent(req.id)) { setRepro(r); setMessage("Reproduction completed; compare the stored and recomputed hashes below."); } }
      else { const { blob, filename } = await api.exportStudy(study.study_id, kind, req.signal); if (guard.current.isCurrent(req.id)) { saveBlob(blob, filename); setMessage(`${kind.toUpperCase()} export prepared, watermarked SYNTHETIC_EXAMPLE.`); } } }
    catch (e) { if (guard.current.isCurrent(req.id) && !req.signal.aborted) { setError(describe(e).text); setFresh(false); } } finally { if (guard.current.isCurrent(req.id)) setBusy(""); }
  }
  async function modelAct(name: string, fn: (s: AbortSignal) => Promise<unknown>) {
    const req = guard.current.begin(); setBusy(name); setError(""); setMessage("");
    try { const out = await fn(req.signal); if (!guard.current.isCurrent(req.id)) return; if (name === "shadow") setRemaining((out as api.ShadowOutcome).remaining); else if (name !== "infer") setRemaining(0); if (modelId) { const v = await api.getModel(modelId, req.signal); if (guard.current.isCurrent(req.id)) { setMessage(`${words(name)} completed. Model state: ${words(v.state)}.`); await loadModel(() => Promise.resolve(v)); } } await loadModels(s => api.listModels(s), api.phaseOfList); setInference(null); }
    catch (e) { if (guard.current.isCurrent(req.id) && !req.signal.aborted) { setError(describe(e).text); if (modelId) void loadModel(s => api.getModel(modelId, s)); } }
    finally { if (guard.current.isCurrent(req.id)) { setBusy(""); setTimeout(() => document.getElementById("cand-model-state")?.focus(), 0); } }
  }
  const ready = caps.phase === "ok" && caps.data?.state === "ACTIVE", invalid = study ? api.phaseOfStudy(study) === "invalidated" : false, stale = !!study && (!fresh || !online);
  const off = !online || !!busy || invalid || stale || !ready, s = study?.state;
  const synthetic = (study?.labels ?? model.data?.labels ?? []).includes("SYNTHETIC_EXAMPLE") || caps.data?.mode === "FIXTURE_SYNTHETIC_ONLY";
  const partial = ready && (items.phase === "error" || items.phase === "offline" || models.phase === "error" || models.phase === "offline");
  const topError = caps.phase === "ok" || caps.phase === "loading" ? "" : caps.error;
  const trialIds = (study?.trials ?? []).filter(t => t.status === "COMPLETED").map(t => String(t.trial_id));
  const setF = <K extends keyof Form>(k: K, v: Form[K]) => setForm(f => (f ? { ...f, [k]: v } : f));
  const numField = (label: string, k: keyof Form, min = 0) => <label className="flex flex-col gap-1 text-sm">{label}<input type="number" min={min} step="any" className={field} value={numberDrafts[k] ?? String(form?.[k] ?? "")} onChange={e => { const value = e.target.value; setNumberDrafts(p => ({ ...p, [k]: value })); setF(k, (value.trim() ? Number(value) : Number.NaN) as never); }} /></label>;
  const textField = (label: string, k: keyof Form, wide = false) => <label className={`flex flex-col gap-1 text-sm ${wide ? "sm:col-span-2" : ""}`}>{label}<input className={field} value={String(form?.[k] ?? "")} onChange={e => setF(k, e.target.value as never)} /></label>;

  return <div className="min-w-0 space-y-5">
    <header className="space-y-2"><h1 className="text-2xl font-semibold">Candidate models</h1>
      <p>Experimental, preregistered factor and regime candidates compared with simple baselines on chronological windows. Results describe association on synthetic fixtures and make no claim of predictive value.</p></header>
    <Banner synthetic={synthetic} />
    <Live>{message}</Live><div id="cand-errors" tabIndex={-1} role="group" aria-label="Research action errors"><Alert>{error}</Alert><Alert>{topError}</Alert></div>
    {!online && <p role="status" data-testid="offline-note">Offline: results are STALE and cannot be refreshed. Reconnect and reload before running anything.</p>}
    {stale && online && study && <p role="status" data-testid="stale-note">STALE / UNVERIFIED: the open study has not been confirmed against the server since the last failure or reconnect.</p>}
    {partial && <p role="status" data-testid="partial-note">Partial data: {items.phase === "error" || items.phase === "offline" ? "the study list" : ""}{models.phase === "error" || models.phase === "offline" ? " the model list" : ""} could not be loaded; other sections are shown.</p>}
    <Section id="cand-status" title="Availability">
      <p data-testid="cap-phase">{caps.phase === "loading" && !caps.data ? "Loading capabilities…" : ready ? "Synthetic fixture research is active. Real-data use remains blocked." : `Candidate models are ${caps.phase === "blocked" ? "BLOCKED" : caps.phase === "offline" ? "OFFLINE" : "unavailable"}. Nothing can run.`}</p>
      {caps.phase === "blocked" && <p className="text-sm" data-testid="blocked-note">Blocked: the server denied access (rights or the fixture gate). No results are shown.</p>}
      <button type="button" className={btn} disabled={!!busy || !online} onClick={() => void refresh()}>Reload server state</button>
    </Section>
    {ready && <>
      <Section id="cand-open" title="Open or register a study">
        {items.phase === "empty" || (items.data && items.data.length === 0) ? <p data-testid="studies-empty">No candidate studies exist yet. Register one below.</p> :
          <label className="flex flex-col gap-2 text-sm">Registered studies<select className={`${field} max-w-full`} value={open} onChange={e => void openStudy(e.target.value)} disabled={!!busy}><option value="">Choose a study</option>
            {(items.data ?? []).map(r => <option key={r.study_id} value={r.study_id}>{r.title} — {words(r.state)} / {words(r.adoption_state)}</option>)}</select></label>}
        <details id="cand-form-details"><summary className="min-h-11 cursor-pointer py-2">Preregister a new candidate study</summary>
          {form && caps.data?.defaults ? <form className="space-y-3" noValidate onSubmit={e => { e.preventDefault(); const bad = formProblems(form); if (bad) { setError(bad); (document.getElementById("cand-form-details") as HTMLDetailsElement | null)?.setAttribute("open", ""); requestAnimationFrame(() => document.getElementById("cand-errors")?.focus()); return; } if (form && caps.data?.defaults) void act("register", sg => api.register(buildSpec(form, caps.data!.defaults!), sg)); }}>
            <div className="grid min-w-0 gap-3 sm:grid-cols-2">{textField("Title", "title", true)}{textField("Hypothesis", "hypothesis", true)}{textField("Null hypothesis", "nullHypothesis", true)}{textField("Research family (identifier)", "family")}
              {numField("Horizon (sessions)", "horizon", 1)}{numField("Rebalance every (sessions)", "every", 1)}
              <label className="flex flex-col gap-1 text-sm">Rebalance start<input type="date" className={field} value={form.start} onChange={e => setF("start", e.target.value)} /></label>
              <label className="flex flex-col gap-1 text-sm">Rebalance end<input type="date" className={field} value={form.end} onChange={e => setF("end", e.target.value)} /></label>
              {numField("Minimum cohort size", "minCohort", 3)}{numField("Search budget", "budget", 1)}</div>
            <fieldset className="space-y-1"><legend className="text-sm font-medium">Factors</legend><div className="flex flex-wrap gap-4 text-sm">{FACTORS.map(n => <label key={n} className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={form.features.includes(n)} onChange={e => setF("features", e.target.checked ? [...form.features, n] : form.features.filter(x => x !== n))} />{n}</label>)}</div></fieldset>
            <fieldset className="space-y-2"><legend className="text-sm font-medium">Candidates</legend><div className="flex flex-wrap gap-4 text-sm">
              <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={form.sectorZ} onChange={e => setF("sectorZ", e.target.checked)} />Sector-relative robust z</label>
              <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={form.ridge} onChange={e => setF("ridge", e.target.checked)} />Ridge rank</label>
              <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={form.regime} onChange={e => setF("regime", e.target.checked)} />Regime ridge</label></div>
              <div className="grid min-w-0 gap-3 sm:grid-cols-3">{textField("Ridge alphas (comma separated)", "ridgeAlphas")}{textField("Regime ridge alphas", "regimeAlphas")}{textField("Volatility lookbacks", "regimeLookbacks")}</div></fieldset>
            <label className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" checked={form.legacy} onChange={e => setF("legacy", e.target.checked)} />Compare with saved legacy_v1 generations (required by default)</label>
            <label className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" checked={form.controlledObservation} onChange={e => setF("controlledObservation", e.target.checked)} aria-describedby="observation-assumption" />Use declared stable-direction synthetic fixture</label>
            <p id="observation-assumption" className="text-sm">Off by default: unknown directional processes remain BLOCKED. This request needs a matching generator assertion in the dataset manifest. It demonstrates synthetic mechanics and does not validate the assumption, predictive value or baseline superiority.</p>
            <details><summary className="min-h-11 cursor-pointer py-2 text-sm">Adoption rule, split plan and controls</summary><div className="grid min-w-0 gap-3 sm:grid-cols-3">{numField("Minimum test dates", "minTestDates", 6)}{numField("Minimum median cohort", "minMedianCohort", 5)}{numField("Minimum IC margin", "minMargin")}
              <label className="flex flex-col gap-1 text-sm">Split mode<select className={field} value={form.mode} onChange={e => setF("mode", e.target.value as Form["mode"])}><option>EXPANDING</option><option>ROLLING</option></select></label>
              {numField("Train sessions", "train", 10)}{numField("Validation sessions", "validation", 5)}{numField("Step sessions", "step", 1)}{numField("Embargo sessions", "embargo")}{numField("Test sessions", "test", 10)}{numField("Control draws", "draws", 20)}{numField("Control seed", "seed")}</div></details>
            <p className="text-sm">Uncertainty is always UNVERIFIED: no p-value or confidence interval is produced.</p>
            <button type="submit" className={primary} disabled={off}>Register study</button></form> : <p className="text-sm">The server did not supply session defaults, so the form is unavailable.</p>}
        </details>
      </Section>
      <Section id="cand-flow" title="Study workflow">
        <ol className="flex flex-wrap gap-3 text-sm" aria-label="Study steps"><li>1 Register</li><li>2 Lock</li><li>3 Search</li><li>4 Single-use locked test</li><li>5 Reproduce / export</li></ol>
        {study ? <>
          <p data-testid="cand-state" className="text-sm">State: <strong>{words(study.state)}</strong> · Adoption: <strong>{words(study.adoption_state)}</strong> · Test: {words(study.test_status)} · Validity: <Chip tone={invalid ? "bad" : "plain"}>{words(study.validity.status)}</Chip> {study.labels.map(l => <Chip key={l} tone="warn">{l}</Chip>)}</p>
          <p className="break-all text-xs">Study {study.study_id}</p><p className="text-sm">{invalid ? "The study is INVALIDATED: results and exports are withheld." : STEP_TEXT[study.state]}</p>
          <div className="flex flex-wrap gap-3">
            <button type="button" className={btn} disabled={off || s !== "REGISTERED"} onClick={() => void act("lock", sg => api.action(study.study_id, "lock", sg))}>Lock specification</button>
            <button type="button" className={btn} disabled={off || s !== "LOCKED"} onClick={() => void act("search", sg => api.action(study.study_id, "search", sg))}>Run search</button>
            <button type="button" className={btn} ref={testRef} disabled={off || s !== "SELECTED_TEST_PENDING" || study.test_status === "PREVIOUSLY_EXPOSED_WINDOW"} onClick={() => setDialog("test")}>Run locked test</button></div>
          {study.test_status === "PREVIOUSLY_EXPOSED_WINDOW" && <p className="text-sm" data-testid="exposed-note">Previously exposed or reserved held-out window: the locked test cannot be opened again.</p>}
          {busy && <p role="status">{words(busy)} in progress. This can take a minute…</p>}</> : <p className="text-sm">{items.phase === "ok" ? "Choose a study above, or register a new one." : "No study is open."}</p>}
      </Section>
      <ConfirmDialog open={dialog === "test"} opener={testRef} title="Evaluate the locked test once?" confirmLabel="Evaluate once" busy={!!busy} onCancel={() => setDialog("")} onConfirm={() => { setDialog(""); if (study) void act("test", sg => api.action(study.study_id, "test", sg)); }}>
        <p>The locked test window will be evaluated <strong>once</strong>. The result is final: it cannot be run again and the candidate cannot be re-tuned. The verdict is descriptive and at most shadow-only; promotion stays blocked.</p></ConfirmDialog>
      <ConfirmDialog open={dialog === "kill"} withReason opener={killRef} title="Kill this experimental model?" confirmLabel="Kill model" busy={!!busy} onCancel={() => setDialog("")} onConfirm={r => { setDialog(""); const m = modelId; if (m) void modelAct("kill", sg => api.kill(m, r, sg)); }}>
        <p>Inference and shadow runs stop immediately. Accepted research history is untouched, and the model can be restored later with a reason.</p></ConfirmDialog>
      <ConfirmDialog open={dialog === "restore"} withReason opener={restoreRef} title="Restore this experimental model?" confirmLabel="Restore model" busy={!!busy} onCancel={() => setDialog("")} onConfirm={r => { setDialog(""); const m = modelId; if (m) void modelAct("restore", sg => api.restore(m, r, sg)); }}>
        <p>Restore is refused if a live integrity, rights or method check is failing.</p></ConfirmDialog>
      {study && <Tabs tabs={TABS} active={tab} onChange={setTab}>
        {invalid && RESULT_TABS.has(tab) ? <p role="status" className="rounded border-2 border-warn p-3 text-sm" data-testid="withheld">INVALIDATED — results withheld. Source rights, the archive or the evaluation code changed after the lock, so no numbers are shown. Reasons: {study.validity.reasons.map(words).join(", ") || "not stated"}.</p> :
          tab === "definitions" ? <Definitions study={study} /> : tab === "diagnostics" ? <Diagnostics study={study} /> : tab === "comparison" ? <Comparison study={study} /> : tab === "trials" ? <Trials study={study} /> : tab === "adoption" ? <Adoption study={study} /> :
          tab === "provenance" ? <Provenance study={study} model={liveModel} /> :
          tab === "shadow" ? <Shadow models={models.data ?? []} model={liveModel} remaining={remaining} selected={liveModel?.model_id ?? modelId} onSelect={mid => { const row = (models.data ?? []).find(m => m.model_id === mid); if (row) void openStudy(row.study_id); }} busy={busy} online={online} inference={inference} study={study}
            onShadow={() => modelId && void modelAct("shadow", sg => api.shadow(modelId, sg))} onInfer={() => { if (modelId) { setBusy("infer"); const asked = modelId; const req = guard.current.begin(); api.infer(asked, req.signal).then(out => { if (!guard.current.isCurrent(req.id) || studyRef.current?.model_id !== asked || out.model_id !== asked) return; setInference(out); setMessage(`Preview ready: ${out.scores.length} listings, ordered by listing id.`); }).catch(e => { if (guard.current.isCurrent(req.id) && !req.signal.aborted) setError(describe(e).text); }).finally(() => { if (guard.current.isCurrent(req.id)) setBusy(""); }); } }}
            onKill={() => setDialog("kill")} onRestore={() => setDialog("restore")} killRef={killRef} restoreRef={restoreRef} /> :
          tab === "capabilities" ? (caps.data ? <CapabilityPanel caps={caps.data} /> : null) :
          <Methodology caps={caps.data} study={study} repro={repro} trialIds={trialIds} target={target} onTarget={setTarget} onReproduce={() => void output("reproduce")} onExport={f => void output(f)} busy={busy} online={online} />}
      </Tabs>}
      {!study && <Tabs tabs={TABS.filter(t => ["shadow", "capabilities", "methodology"].includes(t.id))} active={["shadow", "capabilities", "methodology"].includes(tab) ? tab : "capabilities"} onChange={setTab}>
        {tab === "shadow" ? <Shadow models={models.data ?? []} model={model.data} remaining={0} selected={model.data?.model_id ?? ""} study={null} busy={busy} online={online} inference={inference} onSelect={mid => { const row = (models.data ?? []).find(m => m.model_id === mid); if (row) void openStudy(row.study_id); }}
          onShadow={() => undefined} onInfer={() => undefined} onKill={() => undefined} onRestore={() => undefined} killRef={killRef} restoreRef={restoreRef} /> :
          tab === "methodology" ? <Methodology caps={caps.data} study={null} repro={null} trialIds={[]} target={target} onTarget={setTarget} onReproduce={() => undefined} onExport={() => undefined} busy={busy} online={online} /> : (caps.data ? <CapabilityPanel caps={caps.data} /> : null)}</Tabs>}
    </>}
    {!ready && caps.data === null && caps.phase !== "loading" && <Tabs tabs={[{ id: "methodology", label: "Methodology" }]} active="methodology" onChange={() => undefined}>
      <Methodology caps={null} study={null} repro={null} trialIds={[]} target="TEST" onTarget={() => undefined} onReproduce={() => undefined} onExport={() => undefined} busy="" online={online} /></Tabs>}
  </div>;
}
