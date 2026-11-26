"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getCapabilities, getExperiment, listExperiments, lockExperiment, registerExperiment, runHeldOutTest, searchExperiment, type Capabilities, type Experiment } from "@/lib/lab/api";
import { build, defaultForm, type Form } from "@/lib/lab/spec";
import { words } from "@/lib/lab/format";
import HypothesisForm from "./HypothesisForm";
import ResultTabs from "./ResultTabs";
import Workflow, { ConfirmTest } from "./Workflow";
import { SyntheticBanner } from "./Overview";
import { Alert, Live, Section, SelectField, btn, failure, useLatest, useMessage } from "./ui";

export default function LabClient() {
  const [caps, loadCaps] = useLatest<Capabilities>(), [list, loadList] = useLatest<Awaited<ReturnType<typeof listExperiments>>>();
  const [form, setFormState] = useState<Form>(() => defaultForm(null)), touched = useRef(false), [showErrors, setShowErrors] = useState(false);
  const [exp, setExp] = useState<Experiment | null>(null), [busy, setBusy] = useState<string | null>(null), [actError, setActError] = useState(""), [regError, setRegError] = useState(""), [status, setStatus] = useMessage();
  const [online, setOnline] = useState(true), [confirm, setConfirm] = useState(false), [refresh, setRefresh] = useState(0), [open, setOpen] = useState("");
  const seq = useRef(0), ctl = useRef<AbortController | null>(null), testButton = useRef<HTMLButtonElement | null>(null);
  useEffect(() => { const u = () => setOnline(navigator.onLine); u(); window.addEventListener("online", u); window.addEventListener("offline", u); return () => { window.removeEventListener("online", u); window.removeEventListener("offline", u); }; }, []);
  useEffect(() => () => ctl.current?.abort(), []);
  useEffect(() => { if (online) { void loadCaps(s => getCapabilities(s)); void loadList(s => listExperiments(s)); } }, [online, loadCaps, loadList]);
  const data = caps.data;
  useEffect(() => { if (data && !touched.current) { touched.current = true; setFormState(defaultForm(data)); } }, [data]);
  const setForm = useCallback((f: Form) => { touched.current = true; setFormState(f); }, []);
  const built = useMemo(() => build(form, data), [form, data]);
  const ready = data?.state === "ACTIVE";

  /** One action at a time. A newer action aborts the older one and its answer is ignored. Failures leave the experiment on screen. */
  async function act(name: string, loader: (signal: AbortSignal) => Promise<Experiment>, done: (e: Experiment) => string, where: "flow" | "form" = "flow") {
    ctl.current?.abort(); const mine = ++seq.current, c = new AbortController(); ctl.current = c; setBusy(name); setActError(""); setRegError("");
    try {
      const e = await loader(c.signal); if (mine !== seq.current) return;
      setExp(e); setStatus(done(e)); setRefresh(n => n + 1); void loadList(s => listExperiments(s));
      if (["register", "open", "lock", "search", "test"].includes(name)) setTimeout(() => document.getElementById("lab-flow-h")?.focus(), 0);
    } catch (err) {
      if (mine !== seq.current || c.signal.aborted) return;
      const f = failure(err); (where === "form" ? setRegError : setActError)(f.text);
      if (["lock", "search", "test"].includes(name) && ["TIMEOUT", "OFFLINE"].includes(f.kind) && exp) {
        try { const truth = await getExperiment(exp.experiment_id, c.signal); if (mine === seq.current) { setExp(truth); setRefresh(n => n + 1); setStatus(`Recovered server state: ${words(truth.state)}. Check this state before retrying.`); setTimeout(() => document.getElementById("lab-flow-h")?.focus(), 0); } }
        catch { if (mine === seq.current) setActError(`${f.text} Automatic state recovery failed; reload this experiment after reconnecting before retrying.`); }
      }
    } finally { if (mine === seq.current) { setBusy(null); if (["lock", "search", "test"].includes(name)) setTimeout(() => document.getElementById("lab-flow-h")?.focus(), 0); } }
  }
  const register = () => { setShowErrors(true); if (!built.spec) { const id = built.problems[0]?.id; setTimeout(() => document.getElementById(id === "lab-signal" ? "lab-sig-h" : id ?? "lab-title")?.focus(), 0); return; }
    void act("register", s => registerExperiment(built.spec!, s), e => e.already_registered ? "This exact specification was already registered; the existing experiment is open. Nothing new was created." : "Registered. Next: lock the manifest.", "form"); };
  const id = exp?.experiment_id ?? "";
  const reload = () => void act("open", s => getExperiment(id, s), e => `Reloaded: ${words(e.state)}.`);
  const closeDialog = () => { setConfirm(false); setTimeout(() => testButton.current?.focus(), 0); };
  const test = () => { setConfirm(false); void act("test", s => runHeldOutTest(id, s), e => e.test_already_evaluated ? "The held-out test had already been evaluated; the stored result is shown and nothing was re-run." : `Held-out test evaluated once. Result hash ${e.test?.result_hash?.slice(0, 16) ?? ""}…`); };
  const items = list.data ?? [];
  const m = exp?.manifest;
  return <div className="min-w-0 space-y-5">
    <header className="space-y-2"><h1 className="text-2xl font-semibold">Research laboratory</h1>
      <p className="break-words text-sm text-muted">Preregister a hypothesis, lock its data and code, search on train and validation windows, then evaluate a held-out window once. It is a paper simulation on an archive: not a forecast, a recommendation or a record of trading.</p></header>
    {exp ? <SyntheticBanner labels={exp.labels} /> : data?.mode === "FIXTURE_SYNTHETIC_ONLY" ? <SyntheticBanner labels={["SYNTHETIC_EXAMPLE"]} /> : null}

    <Section id="lab-status" title="What the laboratory holds">
      {caps.phase === "loading" || caps.phase === "idle" ? <p role="status" className="text-sm">Loading the laboratory status…</p> : caps.phase === "error" ? <><Alert>{caps.error?.text}</Alert><button type="button" className={btn} disabled={!online} onClick={() => void loadCaps(s => getCapabilities(s))}>Try again</button></> : data && <>
        <p className="break-words text-sm">State <strong>{data.state}</strong> · archive <strong>{words(data.archive_state)}</strong> · mode <strong>{words(data.mode)}</strong> · empirical use <strong>{data.empirical_use.startsWith("BLOCKED") ? "blocked (no licensed historical source)" : "per rights"}</strong> · {data.experiments} experiment{data.experiments === 1 ? "" : "s"} registered. Engine {data.engine_version}.
          {data.coverage.sessions ? ` Archive sessions ${data.coverage.sessions.first} to ${data.coverage.sessions.last} (${data.coverage.sessions.count}).` : " No session calendar is archived."}</p>
        {data.state !== "ACTIVE" && <p role="status" className="text-sm">The laboratory store is not active, so nothing can be registered or run.</p>}
        <ul className="list-disc space-y-1 pl-5 text-sm text-muted">{data.limitations.map((l, i) => <li key={i} className="break-words">{l}</li>)}</ul></>}
      {!online && <p role="status" className="text-sm">Offline: the laboratory needs the server.</p>}
    </Section>

    <Section id="lab-open" title="Open an experiment">
      {items.length === 0 ? <p className="text-sm" role="status">{list.phase === "loading" ? "Loading experiments…" : list.phase === "error" ? "The experiment list could not be loaded." : "No experiments have been registered yet."}</p> : <div className="flex flex-wrap items-end gap-3">
        <SelectField id="lab-open-select" label="Registered experiments" value={open} onChange={setOpen} className="min-w-0 flex-1" options={[{ value: "", label: "Choose an experiment…" }, ...items.map(i => ({ value: i.experiment_id, label: `${i.title} (${i.experiment_id.slice(0, 12)}…)` }))]} />
        <button type="button" className={btn} disabled={!online || !open || (busy !== null && busy !== "open")} onClick={() => void act("open", s => getExperiment(open, s), e => `Opened ${e.spec.title}: ${words(e.state)}.`)}>Open</button></div>}
      {(list.data?.unreadable ?? 0) > 0 && <p role="status">{list.data?.unreadable} items could not be read.</p>}
      <Alert>{list.phase === "error" && caps.phase !== "error" ? list.error?.text : ""}</Alert>
    </Section>

    <HypothesisForm form={form} setForm={setForm} caps={data} built={built} showErrors={showErrors} onSubmit={register} busy={busy === "register"} online={online} ready={ready && busy === null} serverError={regError} />

    <Workflow exp={exp} busy={busy} online={online} status={status} error={actError} testButton={testButton}
      onLock={() => void act("lock", s => lockExperiment(id, s), e => `Locked. Manifest ${e.manifest?.manifest_hash.slice(0, 12) ?? ""}…`)} onSearch={() => void act("search", s => searchExperiment(id, s), e => e.state === "SEARCH_INCOMPLETE" ? `The search stopped early: ${e.trials_recorded} of ${e.trials_expected} configurations. Run it again to continue.` : `Search finished: ${words(e.state)}.`)} onAskTest={() => setConfirm(true)} />
    {exp && <div className="flex flex-wrap gap-3"><button type="button" className={btn} disabled={!online || busy !== null} onClick={reload}>Reload this experiment’s state</button></div>}
    <ConfirmTest open={confirm} onCancel={closeDialog} onConfirm={test} busy={busy === "test"} window={m ? `${m.test_window.first} to ${m.test_window.last}` : "the locked held-out window"} />
    {exp && <ResultTabs key={exp.experiment_id} exp={exp} online={online} refreshKey={refresh} />}
    <Live>{""}</Live>
  </div>;
}
