"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "@/lib/event-study/api";
import { Alert, Live, Section, btn, failure, useLatest } from "../lab/ui";
import { ConfirmTest } from "../lab/Workflow";
import { Data, EvidenceLinks, EventCharts, SpecEditor, block, words } from "./Data";
function eventFailure(e: unknown): string {
  const f = e && typeof e === "object" && "code" in e && "text" in e ? e as ReturnType<typeof failure> : failure(e);
  const messages: Record<string, string> = {
    EVIDENCE_RIGHTS_BLOCKED: "Current event evidence rights are blocked. Restricted results are withheld.",
    EVENT_SOURCE_BINDING_INVALID: "Original event evidence changed or is no longer authorized. Results are withheld.",
    RIGHTS_OR_INPUTS_CHANGED: "Source rights or study inputs changed. Reload the server state; restricted results are withheld.",
    EXPORT_REFUSED: "Export refused: current source text/metadata redistribution rights or study validity are insufficient. Recheck rights and server state.",
    STUDY_INVALIDATED: "The study is invalidated. Results and exports are withheld.",
    INPUTS_CHANGED_SINCE_REGISTRATION: "Inputs changed since registration. Register a new immutable study using authorized inputs.",
    RESEARCH_SPLIT_CONFLICT: "This research split overlaps another reserved held-out window. Use compatible chronological boundaries; existing locks remain immutable.",
    OOS_WINDOW_PREVIOUSLY_EXPOSED: "This held-out period was already consumed. It cannot be tested again through another study.",
    NO_ELIGIBLE_EVENTS: "No eligible events satisfy the registered coverage and evidence policy.",
    NO_VALID_CANDIDATE: "No valid candidate is available for held-out evaluation."
  };
  return f.code && messages[f.code] ? messages[f.code] : f.text;
}
export default function EventStudyClient() {
  const [caps, loadCaps] = useLatest<api.Block>(), [items, loadItems] = useLatest<api.Block[]>();
  const [spec, setSpec] = useState<api.Block | null>(null), [study, setStudy] = useState<api.Study | null>(null), [open, setOpen] = useState("");
  const [studyFresh, setStudyFresh] = useState(false);
  const studyRef = useRef<api.Study | null>(null);
  useEffect(() => { studyRef.current = study; }, [study]);
  const [busy, setBusy] = useState(""), [error, setError] = useState(""), [message, setMessage] = useState(""), [online, setOnline] = useState(true), [confirm, setConfirm] = useState(false), [repro, setRepro] = useState<api.Block | null>(null);
  const refreshSequence = useRef(0);
  const sequence = useRef(0), ctl = useRef<AbortController | null>(null), testButton = useRef<HTMLButtonElement>(null), initialized = useRef(false);
  useEffect(() => { const update = () => { setOnline(navigator.onLine); setStudyFresh(false); }; update(); window.addEventListener("online", update); window.addEventListener("offline", update); return () => { ctl.current?.abort(); window.removeEventListener("online", update); window.removeEventListener("offline", update); }; }, []);
  const refreshAvailability = useCallback(async () => {
    const refreshVersion = ++refreshSequence.current, generation = sequence.current;
    setStudyFresh(false);
    const [available] = await Promise.all([loadCaps(s => api.getCapabilities(s)), loadItems(s => api.listStudies(s))]);
    if (refreshVersion !== refreshSequence.current || generation !== sequence.current) return;
    const previous = studyRef.current;
    if (!previous || available?.state !== "ACTIVE") return;
    try { const fresh = await api.getStudy(previous.study_id); if (refreshVersion === refreshSequence.current && generation === sequence.current) { setStudy(fresh); setStudyFresh(true); } }
    catch (e) { setError(eventFailure(e)); }
  }, [loadCaps, loadItems]);
  useEffect(() => {
    if (!online) return;
    // Strict Mode replays setup/cleanup before this timer runs. Cancel the first setup
    // so a development remount cannot consume both bounded backend worker slots.
    const pending = setTimeout(() => { void refreshAvailability(); }, 0);
    return () => clearTimeout(pending);
  }, [online, refreshAvailability]);
  useEffect(() => { const d = block(caps.data?.defaults); if (d && !initialized.current) { initialized.current = true; setSpec(Object.fromEntries(Object.entries(d).filter(([k]) => k !== "spec_version"))); } }, [caps.data]);
  async function act(name: string, fn: (s: AbortSignal) => Promise<api.Study>) {
    ctl.current?.abort(); const mine = ++sequence.current, c = new AbortController(); ctl.current = c; setBusy(name); setError(""); setMessage(""); setRepro(null);
    try { const out = await fn(c.signal); if (mine !== sequence.current) return; setStudy(out); setStudyFresh(true); setMessage(`${words(name)} completed. Server state: ${words(out.state)}.`); void loadItems(s => api.listStudies(s)); }
    catch (e) { if (mine !== sequence.current || c.signal.aborted) return; setError(`${eventFailure(e)} Check the server state before retrying a mutation.`); if (study && name !== "register") { try { const truth = await api.getStudy(study.study_id, c.signal); if (mine === sequence.current) { setStudy(truth); setStudyFresh(true); } } catch { setStudy(null); setStudyFresh(false); } } }
    finally { if (mine === sequence.current) { setBusy(""); setTimeout(() => document.getElementById("event-flow-h")?.focus(), 0); } }
  }
  async function output(kind: "json" | "csv" | "reproduce", target = "TEST") {
    if (!study) return; const id = study.study_id; setBusy(kind); setError(""); const c = new AbortController(); ctl.current = c;
    try { if (kind === "reproduce") { setRepro(await api.reproduce(id, target, c.signal)); setMessage("Reproduction completed; inspect both hashes and the match state below."); }
      else { const { blob, filename } = await api.exportStudy(id, kind, c.signal); const url = URL.createObjectURL(blob), a = document.createElement("a"); a.href = url; a.download = filename; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); setMessage(`Downloaded ${kind.toUpperCase()} with manifest and limitations.`); } }
    catch (e) { if (!c.signal.aborted) { setError(eventFailure(e)); setStudyFresh(false); } } finally { if (!c.signal.aborted) setBusy(""); }
  }
  const state = study?.state, invalid = study?.validity?.status === "INVALIDATED" || study?.validity?.results_visible === false;
  const emptyCohort = study?.cohort?.state === "EMPTY" || study?.cohort?.state === "BLOCKED";
  const ready = caps.data?.state === "ACTIVE" && caps.phase === "ready";
  const stale = !!study && (!studyFresh || !online || !ready);
  const priorExposed = study?.test_status === "PREVIOUSLY_EXPOSED_WINDOW";
  const off = !online || !!busy || invalid || emptyCohort || stale || !ready;
  const reports: [string, api.Block][] = []; const validation = block(study?.selection?.validation_report); if (validation) reports.push(["Validation", validation]); if (study?.test) reports.push(["Held-out test", study.test]);
  return <div className="min-w-0 space-y-5">
    <header className="space-y-2"><h1 className="text-2xl font-semibold">Event studies</h1><p>Study verified events as known at the time, then compare contextual candidates with a frozen technical baseline on chronological windows.</p></header>
    <p className="rounded border border-warn p-3 text-sm">SYNTHETIC EXAMPLE · Not enough licensed history for empirical research. Descriptive association is not causation. No validated prediction, recommendation, score change or trading.</p>
    <Live>{message}</Live><Alert>{error}</Alert><Alert>{caps.error ? eventFailure(caps.error) : null}</Alert>
    {!online && <p role="status">Offline: results are not refreshed; reconnect and reload server state before running anything.</p>}
    <Section id="event-capability" title="Availability and rights"><p>{caps.phase === "loading" ? "Loading capabilities…" : ready ? "Synthetic fixture research active. Real-data use remains blocked." : "Studies unavailable. No research can run."}</p>{caps.data && <details><summary className="min-h-11 cursor-pointer py-2">Coverage, taxonomy and limitations</summary><Data value={caps.data} label="Capabilities" /></details>}<button className={btn} disabled={!!busy || !online || caps.phase === "loading" || items.phase === "loading"} onClick={() => void refreshAvailability()}>Refresh availability</button></Section>
    <Section id="event-open" title="Open a study"><label className="flex flex-col gap-2 text-sm">Registered studies<select className="min-h-11 max-w-full rounded border border-border bg-surface-2 p-2" value={open} onChange={e => setOpen(e.target.value)}><option value="">Choose a study</option>{items.data?.map(i => <option key={String(i.study_id)} value={String(i.study_id)}>{String(i.title)} · {String(i.state)}</option>)}</select></label><button className={btn} disabled={!open || !online || !!busy || !ready} onClick={() => void act("open", s => api.getStudy(open, s))}>Open study</button><Alert>{items.error ? eventFailure(items.error) : null}</Alert></Section>
    <Section id="event-register" title="Preregister a cohort and hypothesis" hint="Availability times are UTC; event windows use exchange sessions. Candidate and split settings are frozen by locking. Default uncertainty domain UNVERIFIED suppresses inferential claims.">
      {spec ? <form onSubmit={e => { e.preventDefault(); void act("register", s => api.register(spec, s)); }}><div className="space-y-4"><SpecEditor value={spec} onChange={v => setSpec(block(v))} disabled={!ready || !!busy || !online} /><p className="text-sm">Primary event-study inference remains unavailable: clustered uncertainty has no verified calibration. A synthetic domain declaration does not establish an inferential claim. Review confounder exclusions, estimation gaps, overlapping windows and sample clusters.</p><button type="submit" className={btn} disabled={!ready || !!busy || !online}>Register study</button></div></form> : <p>No specification is available from the server.</p>}
    </Section>
    <Section id="event-flow" title="Study workflow"><ol className="flex flex-wrap gap-3 text-sm" aria-label="Study steps"><li>1 Register</li><li>2 Lock manifest</li><li>3 Search train / validation</li><li>4 Single-use held-out test</li><li>5 Reproduce and export</li></ol>
      {study ? <><p data-testid="event-state">State: <strong>{words(study.state)}</strong> · Test: {words(study.test_status)}</p><p className="break-all text-xs">Study {study.study_id}</p>{stale && <p role="status">STALE / UNVERIFIED: current availability or study validity has not been confirmed. Results are withheld until a successful server refresh.</p>}{priorExposed && <p role="status">Previously exposed or reserved held-out window. This period cannot be tested again, including through another study or repackaged archive. Choose genuinely untouched future sessions; preserve the prior search history.</p>}{study.test?.state === "FAILED" && <p role="status">Held-out evaluation FAILED. No usable result was produced. The single-use window remains consumed; inspect the recorded failure and do not retry this test.</p>}{emptyCohort && <p role="status">No eligible event sample. Review exclusions and source rights; locking and evaluation are unavailable.</p>}{invalid && <p role="status">INVALIDATED or rights blocked. Stored results are withheld; execution and export are disabled.</p>}{state === "TEST_RESERVED" && <p role="status">Held-out test reserved and consumed. It may be interrupted; reload its state. A retry is not offered.</p>}{state === "SELECTED_NO_VALID_CANDIDATE" && <p role="status">No valid candidate was selected. The held-out test is unavailable.</p>}{state === "SEARCH_INCOMPLETE" && <p role="status">Partial search. Continue to record the remaining configurations before testing.</p>}{state === "TEST_EVALUATED" && <p role="status">Held-out window consumed once. This result cannot be re-tuned or run again.</p>}<div className="flex flex-wrap gap-3"><button className={btn} disabled={off || state !== "REGISTERED"} onClick={() => void act("lock", s => api.action(study.study_id, "lock", s))}>Lock manifest</button><button className={btn} disabled={off || !["LOCKED", "SEARCH_INCOMPLETE"].includes(study.state)} onClick={() => void act("search", s => api.action(study.study_id, "search", s))}>{state === "SEARCH_INCOMPLETE" ? "Continue search" : "Run search"}</button><button ref={testButton} className={btn} disabled={off || priorExposed || state !== "SELECTED_TEST_PENDING"} onClick={() => setConfirm(true)}>Run held-out test</button><button className={btn} disabled={!online || !!busy} onClick={() => void act("reload", s => api.getStudy(study.study_id, s))}>Reload server state</button></div></> : <p>Register or open a study to begin.</p>}
      {busy && <p role="status">{words(busy)} in progress…</p>}
    </Section>
    <ConfirmTest open={confirm} busy={!!busy} window="the locked event-study test sessions" onCancel={() => { setConfirm(false); testButton.current?.focus(); }} onConfirm={() => { setConfirm(false); if (study) void act("test", s => api.action(study.study_id, "test", s)); }} />
    {study && <>
      <Section id="event-spec" title="Registered specification and validity"><details><summary className="min-h-11 cursor-pointer py-2">Complete registered specification</summary><Data value={study.spec} label="Registered specification" /></details><Data value={stale ? { status: "UNVERIFIED_STALE", results_visible: false } : study.validity} label="Validity" /><Data value={study.labels} label="Labels" /><Data value={study.limitations} label="Limitations" /></Section>
      {!invalid && !stale && <><Section id="event-cohort" title="Event cohort, evidence and exclusions"><Data value={study.cohort?.counts} label="Sample counts" /><details><summary className="min-h-11 cursor-pointer py-2">Events, primary evidence, session alignment, exclusions and confounder clusters</summary><EvidenceLinks cohort={study.cohort} /><Data value={study.cohort} label="Cohort" /></details><p className="text-sm">Information availability and first eligible / tradable sessions are distinct from the occurrence date. Confounders and cluster counts constrain interpretation.</p></Section>
      <Section id="event-selection" title="Candidate trials and multiple testing"><h3 className="font-medium">Selected candidate</h3><Data value={study.selection?.selected} label="Selected candidate" /><h3 className="font-medium">Multiple testing</h3><Data value={study.selection?.multiple_testing} label="Multiple testing" /><details><summary className="min-h-11 cursor-pointer py-2">All attempted trials and selection audit</summary><Data value={study.trials} label="Trials" /><Data value={study.selection} label="Selection and adjustments" /></details></Section>
      {reports.map(([label, report]) => <Section key={label} id={`event-${label.replaceAll(" ", "-")}`} title={label}><p className="text-sm">Raw AR, CAR and return values are fractions: 0.01 = 1%. MSE and delta MSE use squared return fractions. Positive delta MSE means lower context-added error on the same rows; this descriptive comparison does not establish predictive value.</p><EventCharts report={report} label={label} /><Data value={report} label={label} /></Section>)}
      <Section id="event-manifest" title="Locked manifest and reproducibility"><details><summary className="min-h-11 cursor-pointer py-2">Data and code fingerprints, chronological plan, prior test exposure and runtime</summary><Data value={study.manifest} label="Manifest" /></details><div className="flex flex-wrap gap-3"><button className={btn} disabled={off || !study.test} onClick={() => void output("reproduce")}>Reproduce held-out test</button>{study.trials.map(t => typeof t.trial_id === "string" && t.status === "COMPLETED" ? <button key={t.trial_id} className={btn} disabled={off} onClick={() => void output("reproduce", String(t.trial_id))}>Reproduce {t.trial_id}</button> : null)}<button className={btn} disabled={off || !study.test} onClick={() => void output("json")}>Export JSON</button><button className={btn} disabled={off || !study.test} onClick={() => void output("csv")}>Export CSV</button></div>{repro && <Data value={repro} label="Reproduction" />}</Section></>}
    </>}
    <nav aria-label="Related research" className="flex flex-wrap gap-4 text-sm"><Link className="text-accent underline" href="/research">Research laboratory</Link>{process.env.NEXT_PUBLIC_TR_V2_REPLAY === "1" && <Link className="text-accent underline" href="/replay">Point-in-time replay</Link>}{process.env.NEXT_PUBLIC_TR_V2_RELATIONSHIPS === "1" && <Link className="text-accent underline" href="/relationships">Relationships and macro evidence</Link>}</nav>
  </div>;
}
