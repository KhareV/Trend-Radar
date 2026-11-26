"use client";
import { useEffect, useRef } from "react";
import type { Experiment, ExpState } from "@/lib/lab/api";
import { words } from "@/lib/lab/format";
import { ExposureWarning } from "./Overview";
import { Alert, Live, Note, Section, btn, primary } from "./ui";

const STEPS: { key: string; label: string; done: (s: ExpState) => boolean }[] = [
  { key: "register", label: "Register", done: s => s !== "BLOCKED" }, { key: "lock", label: "Lock manifest", done: s => !["BLOCKED", "REGISTERED"].includes(s) },
  { key: "search", label: "Run search", done: s => ["SELECTED_TEST_PENDING", "SELECTED_NO_VALID_CANDIDATE", "TEST_EVALUATED", "TEST_RESERVED"].includes(s) }, { key: "test", label: "Run held-out test", done: s => ["TEST_EVALUATED", "TEST_RESERVED"].includes(s) }];
const NEXT: Record<ExpState, string> = { BLOCKED: "This study is blocked: the archive lacks something it needs, so it cannot be locked. Change the specification and register a new experiment.", REGISTERED: "Next: lock the manifest. This freezes the code, data, schedule and split plan.",
  LOCKED: "Next: run the search over train and validation windows. The held-out window is unreachable during it.", SEARCH_INCOMPLETE: "The search stopped before every configuration was done. Run it again to continue; finished configurations are kept.",
  SELECTED_TEST_PENDING: "A configuration was selected using train and validation sessions only. The held-out test is the last step and can be run once.", SELECTED_NO_VALID_CANDIDATE: "No configuration had a defined validation score, so nothing was selected and the held-out test is not run.",
  TEST_RESERVED: "The held-out window is reserved and consumed. Its evaluation is running or was interrupted; it cannot be started again. Reload to check for a completed result.",
  TEST_EVALUATED: "The held-out test was evaluated once. It cannot be run again or re-tuned in this experiment." };

export function ConfirmTest({ open, onCancel, onConfirm, window: w, busy }: { open: boolean; onCancel: () => void; onConfirm: () => void; window: string; busy: boolean }) {
  const ref = useRef<HTMLDialogElement>(null), cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => { const d = ref.current; if (!d) return; if (open && !d.open) { d.showModal(); cancel.current?.focus(); } if (!open && d.open) d.close(); }, [open]);
  function trap(e: React.KeyboardEvent) {
    if (e.key !== "Tab") return;
    const f = Array.from(ref.current?.querySelectorAll<HTMLElement>("button:not([disabled])") ?? []); if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); } else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
  return <dialog ref={ref} aria-labelledby="lab-confirm-h" aria-describedby="lab-confirm-d" onCancel={e => { e.preventDefault(); onCancel(); }} onKeyDown={trap} className="max-w-[min(32rem,calc(100vw-2rem))] rounded border border-border-strong bg-surface p-5 text-text backdrop:bg-black/60">
    <h2 id="lab-confirm-h" className="text-lg font-semibold">Evaluate the held-out window once?</h2>
    <div id="lab-confirm-d" className="mt-2 space-y-2 text-sm"><p>The held-out window ({w}) will be evaluated <strong>once</strong>. The result is final: it cannot be run again, and the experiment cannot be re-tuned afterwards. A different idea needs a new experiment, which counts toward its family. Earlier use of overlapping windows is disclosed and cannot be undone.</p><p>This experiment’s search did not access this window. Check the prior-exposure warning: other experiments may already have used it.</p></div>
    <div className="mt-4 flex flex-wrap justify-end gap-3"><button ref={cancel} type="button" className={btn} onClick={onCancel}>Cancel</button><button type="button" className={primary} disabled={busy} onClick={onConfirm}>Evaluate once</button></div>
  </dialog>;
}

export default function Workflow({ exp, busy, online, status, error, onLock, onSearch, onAskTest, testButton }: { exp: Experiment | null; busy: string | null; online: boolean; status: string; error: string; onLock: () => void; onSearch: () => void; onAskTest: () => void; testButton: React.RefObject<HTMLButtonElement | null> }) {
  const s = exp?.state, invalid = exp?.validity?.status === "INVALIDATED", off = !online || busy !== null || invalid;
  return <Section id="lab-flow" title="Workflow" hint="Each step is enabled only in the state where the server would accept it.">
    <ol className="grid min-w-0 gap-2 sm:grid-cols-4" aria-label="Experiment steps">{STEPS.map((st, i) => { const done = s ? st.done(s) : false, here = s ? (!done && STEPS.slice(0, i).every(p => p.done(s))) : i === 0;
      return <li key={st.key} aria-current={here ? "step" : undefined} className={`min-w-0 rounded border p-2 text-sm ${here ? "border-accent" : "border-border"}`}><span className="block text-xs text-muted">Step {i + 1}</span>{st.label}<span className="block text-xs text-muted">{done ? "done" : here ? "next" : "waiting"}</span></li>; })}</ol>
    {exp ? <>
      <p className="break-words text-sm" data-testid="flow-state">State: <strong>{words(exp.state)}</strong>{exp.state === "SEARCH_INCOMPLETE" ? ` (${exp.trials_recorded} of ${exp.trials_expected} configurations recorded)` : ""}. {NEXT[exp.state]}</p>
      <ExposureWarning exp={exp} />
      {invalid && <Note>This experiment is INVALIDATED, so locking, searching and testing are disabled: the data, rights or code changed after locking.</Note>}
      <div className="flex flex-wrap gap-3">
        <button type="button" className={btn} disabled={off || s !== "REGISTERED"} onClick={onLock}>{busy === "lock" ? "Locking…" : "Lock manifest"}</button>
        <button type="button" className={btn} disabled={off || !(s === "LOCKED" || s === "SEARCH_INCOMPLETE")} onClick={onSearch}>{busy === "search" ? "Searching…" : s === "SEARCH_INCOMPLETE" ? "Continue search" : "Run search"}</button>
        <button type="button" ref={testButton} className={primary} disabled={off || s !== "SELECTED_TEST_PENDING"} onClick={onAskTest}>{busy === "test" ? "Evaluating…" : s === "TEST_EVALUATED" ? "Run held-out test (already used)" : "Run held-out test"}</button>
      </div>
      {s === "TEST_EVALUATED" && <p className="text-sm" data-testid="test-used">The held-out test has been used. A second run is not offered; asking the server again would only return the stored result.</p>}
    </> : <p className="text-sm">No experiment is open. Register one with the form above, or open an existing one under Compare.</p>}
    <Live>{status}</Live><Alert>{error}</Alert>
  </Section>;
}
