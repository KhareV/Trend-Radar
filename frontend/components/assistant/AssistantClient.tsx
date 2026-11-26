"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { EMPTY_DRAFT, planKey, problemText, validateDraft, type Draft, type FieldId, type Problem } from "@/lib/assistant/form";
import AnswerView from "./AnswerView";
import AskForm from "./AskForm";
import PlanView from "./PlanView";
import { CapabilityPanel, FallbackLinks, PrivacyPanel, StatusBanner, UsagePanel } from "./StatusPanels";
import { useAssistant } from "./useAssistant";
import { Alert, Live, Section, btn } from "./ui";

const focusId = (id: string) => setTimeout(() => { const el = document.getElementById(id); if (el instanceof HTMLElement) el.focus(); }, 0);
const fieldElement = (f: FieldId): string => (f === "mode" ? "ask-mode" : `ask-${f}`);

export default function AssistantClient() {
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const draftRef = useRef<Draft>(EMPTY_DRAFT);
  const [submitted, setSubmitted] = useState(false);
  const [serverProblem, setServerProblem] = useState<Problem | null>(null);
  const resetScopeDraft = useCallback(() => {
    draftRef.current = EMPTY_DRAFT; setDraft(EMPTY_DRAFT);
    setSubmitted(false); setServerProblem(null);
    focusId("ask-h1");
  }, []);
  const a = useAssistant(resetScopeDraft);
  const caps = a.caps.data;
  const ready = a.capsStatus === "ready" && !!caps;

  /** Every edit that shapes the plan ends the plan, its answer and anything running for them. The draft keeps raw text. */
  const patch = useCallback((p: Partial<Draft>) => {
    const before = draftRef.current, next = { ...before, ...p };
    if (p.mode && p.mode !== "MONITOR") next.workspaceAlerts = false;      // alerts are a Monitor-only choice: it cannot linger when the mode changes
    draftRef.current = next; setDraft(next); setServerProblem(null);
    if (planKey(before) !== planKey(next)) a.discard("Inputs changed: the previous plan, answer and any running request were discarded. Build a new plan.");
  }, [a]);
  const reset = useCallback(() => { draftRef.current = EMPTY_DRAFT; setDraft(EMPTY_DRAFT); setSubmitted(false); setServerProblem(null); a.discard("Form cleared: the previous plan and answer were discarded."); focusId("ask-question"); }, [a]);

  const clientProblems = useMemo(() => (submitted ? validateDraft(draft, caps).problems : []), [submitted, draft, caps]);
  const problems = useMemo(() => (serverProblem ? [...clientProblems.filter(p => p.field !== serverProblem.field), serverProblem] : clientProblems), [clientProblems, serverProblem]);

  const submit = useCallback(async () => {
    setSubmitted(true); setServerProblem(null);
    const built = validateDraft(draftRef.current, caps);
    if (!built.request) {
      a.announce(`${built.problems.length} problem${built.problems.length === 1 ? "" : "s"} to fix. First: ${problemText(built.problems[0])}`);
      focusId(fieldElement(built.problems[0].field)); return;
    }
    const result = await a.buildPlan(built.request);
    if (result === null) return;                         // superseded: a newer action owns the focus
    if (result === "OK") { focusId("ask-plan-h"); return; }
    if (result.denied) { focusId("ask-h1"); return; }
    if (result.clearSensitive) {                         // never leave something that looked like a secret in the page
      const cleared = { ...draftRef.current, question: "", notes: "", securities: "", sectors: "", excluded: "" }; draftRef.current = cleared; setDraft(cleared);
      setServerProblem({ field: "question", message: result.text, full: true }); focusId("ask-question"); return;
    }
    if (result.field) { setServerProblem({ field: result.field, message: result.text, full: true }); focusId(fieldElement(result.field)); return; }
    focusId("ask-errors");
  }, [a, caps]);

  // Focus follows the user's own action: the answer heading when a run finishes (never when state is merely scrubbed or reloaded).
  const lastAnswer = useRef(a.answer.phase);
  const answerId = a.answer.data?.usage_id ?? a.answer.error?.text ?? "";
  useEffect(() => { const was = lastAnswer.current; lastAnswer.current = a.answer.phase; if (was === "loading" && (a.answer.phase === "ready" || a.answer.phase === "error")) focusId(a.answer.phase === "ready" ? "ask-answer-h" : "ask-errors"); }, [a.answer.phase, answerId]);

  const errorText = a.answer.error?.text ?? a.plan.error?.text ?? (a.capsStatus === "ready" && a.caps.error ? `Could not reload the assistant's status: ${a.caps.error.text}` : "");
  const busyPlan = a.busy.plan, busyAnswer = a.busy.answer;

  return <div className="min-w-0 space-y-5">
    <header className="space-y-2"><h1 id="ask-h1" tabIndex={-1} className="text-2xl font-semibold">Ask TrendRadar</h1>
      <p>An optional research assistant. Ask a question, review the inspectable read-only plan it compiles, run it, and read an answer in which every claim is labelled, sourced, time-stamped and set against what contradicts it or is missing.</p></header>
    <StatusBanner status={a.capsStatus} caps={caps} online={a.online} />
    <Live>{a.notice}</Live>
    <Alert id="ask-errors">{errorText}</Alert>
    {a.capsStatus === "loading" && <p role="status" data-testid="caps-loading">Checking what the assistant is allowed to do on this server…</p>}
    {a.capsStatus === "denied" && <Section id="ask-denied" title="Assistant unavailable">
      <p className="break-words" data-testid="denied-note">{a.caps.error?.text ?? "The server denied access."} Nothing is shown from the assistant. The deterministic workstation is not affected.</p>
      <button type="button" className={btn} onClick={() => void a.reloadCaps()} disabled={a.busy.caps || !a.online}>Check again</button></Section>}
    {(a.capsStatus === "error" || a.capsStatus === "offline") && <Section id="ask-unreachable" title={a.capsStatus === "offline" ? "Offline" : "Assistant unreachable"}>
      <p className="break-words" data-testid="unreachable-note">{a.caps.error?.text ?? "The assistant could not be reached."} Nothing can be asked until its capabilities are known.</p>
      <button type="button" className={btn} onClick={() => void a.reloadCaps()} disabled={a.busy.caps || !a.online}>Retry</button></Section>}
    {ready && caps && <>
      <Section id="ask-form-section" title="Ask" hint="Step 1 of 3: describe the question. Step 2: review the plan. Step 3: run it.">
        <AskForm draft={draft} patch={patch} caps={caps} universe={a.universe} problems={problems} submit={() => void submit()} reset={reset} disabled={a.caps.stale || a.busy.caps} busy={busyPlan} offline={!a.online} />
        <div className="flex flex-wrap items-center gap-3"><button type="button" className={btn} onClick={() => void a.reloadCaps()} disabled={a.busy.caps || !a.online || busyPlan || busyAnswer}>Reload assistant status</button>
          {a.caps.stale && <span role="status" className="text-xs text-warn" data-testid="caps-stale">STALE: the last status reload failed.</span>}</div>
      </Section>
      <PlanView plan={a.plan} onRun={() => void a.runPlan()} onDelete={() => void a.deletePlan()} onDiscard={() => a.discard("Plan discarded.")} running={busyAnswer} deleting={a.busy.remove} online={a.online} answered={a.answer.phase === "ready"} />
      <AnswerView answer={a.answer} retained={!!a.plan.data?.retain_session} checks={a.citations} onRecheck={s => void a.recheck(s)} online={a.online} />
      <UsagePanel usage={a.usage} limits={caps.limits} onRefresh={() => void a.refreshUsage()} busy={a.busy.usage} online={a.online} />
      <CapabilityPanel caps={caps} />
      <PrivacyPanel caps={caps} />
    </>}
    <FallbackLinks prominent={a.capsStatus !== "ready"} />
  </div>;
}
