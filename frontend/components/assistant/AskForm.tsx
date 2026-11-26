"use client";
import type { ReactNode } from "react";
import type { Capabilities } from "@/lib/assistant/contract";
import { HORIZONS, MODES, RISKS, SOURCE_PRIORITIES, type Draft, type FieldId, type Problem, MODE_INFO, joinLabels, joinRefs, problemText, splitLabels, splitRefs, toggleToken } from "@/lib/assistant/form";
import { words } from "@/lib/assistant/text";
import type { UniverseState } from "./useAssistant";
import { Jump, btn, field, primary } from "./ui";

interface Props {
  draft: Draft; patch: (p: Partial<Draft>) => void; caps: Capabilities; universe: UniverseState; problems: Problem[]; submit: () => void; reset: () => void; disabled: boolean; busy: boolean; offline: boolean;
}
const err = (problems: Problem[], f: FieldId) => { const p = problems.find(x => x.field === f); return p ? problemText(p) : undefined; };
function Field({ id, label, hint, error, children }: { id: FieldId; label: string; hint?: ReactNode; error?: string; children: ReactNode }) {
  return <div className="flex min-w-0 flex-col gap-1">
    <label htmlFor={`ask-${id}`} className="text-sm font-medium">{label}</label>
    {hint && <p id={`hint-${id}`} className="break-words text-xs text-muted">{hint}</p>}
    {children}
    <p id={`err-${id}`} data-testid={`err-${id}`} className={error ? "break-words text-sm text-warn" : "sr-only"}>{error ?? ""}</p>
  </div>;
}
const describedBy = (id: FieldId, hasHint: boolean, error?: string) => [hasHint ? `hint-${id}` : "", error ? `err-${id}` : ""].filter(Boolean).join(" ") || undefined;

export default function AskForm({ draft, patch, caps, universe, problems, submit, reset, disabled, busy, offline }: Props) {
  const modeInfo = new Map(caps.modes.map(m => [m.mode, m]));
  const alertsTool = caps.tools.find(t => t.policy.tool_id === "get_watchlist_alerts");
  const alertsAvailable = !!alertsTool?.available;
  const aiAvailable = caps.ai_mode === "MOCK";
  const maxQ = caps.limits.max_question_chars, maxN = caps.limits.max_context_notes_chars;
  const selected = new Set(splitRefs(draft.securities)), chosenSectors = new Set(splitLabels(draft.sectors));
  const sectors = [...new Set(universe.entries.map(e => e.sector).filter((s): s is string => !!s))].sort().slice(0, 30);
  const discover = draft.mode === "DISCOVER";
  const summary = problems.length ? <div role="alert" data-testid="problem-summary" className="rounded border border-warn p-3 text-sm text-warn">
    <p className="font-medium">{problems.length === 1 ? "1 problem needs fixing before the plan can be built:" : `${problems.length} problems need fixing before the plan can be built:`}</p>
    <ul className="list-disc space-y-1 pl-5">{problems.map(p => <li key={p.field + p.message} className="break-words"><Jump to={p.field === "mode" ? "ask-mode" : `ask-${p.field}`}>{problemText(p)}</Jump></li>)}</ul></div> : null;
  return <form aria-label="Ask TrendRadar" noValidate onSubmit={e => { e.preventDefault(); submit(); }} className="min-w-0 space-y-5" data-testid="ask-form" autoComplete="off">
    {summary}
    <Field id="question" label="Primary research question" error={err(problems, "question")} hint={`Required. ${draft.question.trim().length} of ${maxQ} characters. Do not include credentials or personal data: the server rejects them and does not store or echo them.`}>
      <textarea id="ask-question" rows={3} maxLength={maxQ + 200} className={field} value={draft.question} disabled={disabled} autoComplete="off" spellCheck onChange={e => patch({ question: e.target.value })}
        aria-invalid={!!err(problems, "question")} aria-describedby={describedBy("question", true, err(problems, "question"))} aria-required="true" />
    </Field>
    <fieldset id="ask-mode" tabIndex={-1} className="min-w-0 space-y-2" aria-describedby={describedBy("mode", false, err(problems, "mode"))}>
      <legend className="text-sm font-medium">Task mode</legend>
      <div className="grid min-w-0 gap-2 sm:grid-cols-2">
        {MODES.map(m => {
          const st = modeInfo.get(m), unavailable = !!st && !st.available;
          return <label key={m} className={`flex min-w-0 gap-2 rounded border p-3 text-sm ${draft.mode === m ? "border-accent" : "border-border"} ${unavailable ? "opacity-70" : ""}`}>
            <input type="radio" name="ask-mode" value={m} checked={draft.mode === m} disabled={disabled || unavailable} className="mt-1 h-4 w-4 shrink-0" onChange={() => patch({ mode: m })} aria-describedby={`mode-info-${m}`} />
            <span className="min-w-0"><span className="block font-medium">{MODE_INFO[m].label}{unavailable ? " (unavailable)" : ""}</span>
              <span id={`mode-info-${m}`} className="block break-words text-xs text-muted">{MODE_INFO[m].blurb}{unavailable ? ` Unavailable on this server: ${words(st?.reason_code ?? "not enabled").toLowerCase()}. Monitor needs the optional alerts capability and a bound disposable single-user fixture workspace.` : ""}</span></span>
          </label>;
        })}
      </div>
      <p id="err-mode" data-testid="err-mode" className={err(problems, "mode") ? "break-words text-sm text-warn" : "sr-only"}>{err(problems, "mode") ?? ""}</p>
    </fieldset>
    <Field id="securities" label="Selected securities (optional)" error={err(problems, "securities")}
      hint={draft.mode === "EXPLAIN" ? "Explain: up to 3. Separate with commas or spaces. You may also name a security in the question." : draft.mode === "INVESTIGATE" ? "Investigate: up to 5. Separate with commas or spaces. You may also name a security in the question." : "Optional. Separate references with commas or spaces; unresolved references stay unresolved and are shown in the plan, never guessed."}>
      <input id="ask-securities" className={field} value={draft.securities} disabled={disabled} autoComplete="off" onChange={e => patch({ securities: e.target.value })} aria-invalid={!!err(problems, "securities")} aria-describedby={describedBy("securities", true, err(problems, "securities"))} />
      {universe.phase === "ready" && universe.entries.length > 0 ? <div role="group" aria-label="Fixture universe suggestions" className="flex max-h-40 min-w-0 flex-wrap gap-2 overflow-y-auto" data-testid="universe-picker">
        {universe.entries.slice(0, 40).map(e => <button type="button" key={e.listing_id} aria-pressed={selected.has(e.ticker)} disabled={disabled} className={`${btn} ${selected.has(e.ticker) ? "border-accent" : ""}`} onClick={() => patch({ securities: toggleToken(draft.securities, e.ticker, splitRefs, joinRefs) })}>{e.ticker}<span className="sr-only">{e.name ? `, ${e.name}` : ""}</span></button>)}
      </div> : <p className="text-xs text-muted" data-testid="universe-note">{universe.phase === "loading" ? "Loading fixture suggestions…" : "The fixture universe list is not available here, so type references directly."}</p>}
    </Field>
    <fieldset className="min-w-0 space-y-4 rounded border border-border p-3">
      <legend className="px-1 text-sm font-medium">Analyst context (optional)</legend>
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <Field id="horizon" label="Horizon" error={err(problems, "horizon")}>
          <select id="ask-horizon" className={field} value={draft.horizon} disabled={disabled} onChange={e => patch({ horizon: e.target.value as Draft["horizon"] })}><option value="">Not specified</option>{HORIZONS.map(h => <option key={h} value={h}>{words(h)}</option>)}</select>
        </Field>
        <Field id="risk" label="Risk emphasis" error={err(problems, "risk")}>
          <select id="ask-risk" className={field} value={draft.risk} disabled={disabled} onChange={e => patch({ risk: e.target.value as Draft["risk"] })}><option value="">Not specified</option>{RISKS.map(r => <option key={r} value={r}>{words(r)}</option>)}</select>
        </Field>
      </div>
      <Field id="sectors" label="Sectors to include (Discover only)" error={err(problems, "sectors")} hint="Use exact sector labels from the published fixture generation, separated with semicolons. Unsupported labels are refused.">
        <input id="ask-sectors" className={field} value={draft.sectors} disabled={disabled} autoComplete="off" onChange={e => patch({ sectors: e.target.value })} aria-invalid={!!err(problems, "sectors")} aria-describedby={describedBy("sectors", true, err(problems, "sectors"))} />
        {discover && sectors.length > 0 && <div role="group" aria-label="Sector suggestions" className="flex min-w-0 flex-wrap gap-2">{sectors.map(s => <button type="button" key={s} aria-pressed={chosenSectors.has(s)} disabled={disabled} className={`${btn} ${chosenSectors.has(s) ? "border-accent" : ""}`} onClick={() => patch({ sectors: toggleToken(draft.sectors, s, splitLabels, joinLabels) })}>{s}</button>)}</div>}
        {!discover && <p className="text-xs text-muted">Sector filters shape a Discover screen only. They do not narrow named securities, so leave this empty in this mode.</p>}
      </Field>
      <Field id="excluded" label="Excluded industries (Discover only)" error={err(problems, "excluded")} hint="Only the published sector taxonomy is available: use exact sector labels, separated with semicolons. A finer industry taxonomy is unavailable; unsupported labels are refused.">
        <input id="ask-excluded" className={field} value={draft.excluded} disabled={disabled} autoComplete="off" onChange={e => patch({ excluded: e.target.value })} aria-invalid={!!err(problems, "excluded")} aria-describedby={describedBy("excluded", true, err(problems, "excluded"))} />
      </Field>
      <fieldset id="ask-priorities" tabIndex={-1} className="min-w-0 space-y-1"><legend className="text-sm font-medium">Source priorities</legend>
        <div className="grid min-w-0 gap-1 sm:grid-cols-2">{SOURCE_PRIORITIES.map(p => <label key={p} className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" className="h-4 w-4" checked={draft.priorities.includes(p)} disabled={disabled}
          onChange={e => patch({ priorities: e.target.checked ? [...draft.priorities, p] : draft.priorities.filter(x => x !== p) })} />{words(p)}</label>)}</div>
      </fieldset>
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <Field id="as-of" label="As-of instant" error={err(problems, "as-of")} hint="UTC-aware, e.g. 2026-10-30T10:00:00Z. Empty means the latest published generation. The server decides what is future.">
          <input id="ask-as-of" inputMode="text" className={field} value={draft.asOf} disabled={disabled} autoComplete="off" placeholder="2026-10-30T10:00:00Z" onChange={e => patch({ asOf: e.target.value })} aria-invalid={!!err(problems, "as-of")} aria-describedby={describedBy("as-of", true, err(problems, "as-of"))} />
        </Field>
        <Field id="cutoff" label="Narrower evidence cutoff" error={err(problems, "cutoff")} hint="UTC-aware and not later than the as-of instant. Evidence known after it is excluded.">
          <input id="ask-cutoff" inputMode="text" className={field} value={draft.cutoff} disabled={disabled} autoComplete="off" placeholder="2026-10-29T10:00:00+00:00" onChange={e => patch({ cutoff: e.target.value })} aria-invalid={!!err(problems, "cutoff")} aria-describedby={describedBy("cutoff", true, err(problems, "cutoff"))} />
        </Field>
      </div>
      <Field id="notes" label="Free notes" error={err(problems, "notes")} hint={`Optional. ${draft.notes.length} of ${maxN} characters. Notes are checked for secrets and personal data, then discarded by the server: never stored, echoed, logged or used in the answer.`}>
        <textarea id="ask-notes" rows={2} className={field} value={draft.notes} disabled={disabled} autoComplete="off" onChange={e => patch({ notes: e.target.value })} aria-invalid={!!err(problems, "notes")} aria-describedby={describedBy("notes", true, err(problems, "notes"))} />
      </Field>
    </fieldset>
    <fieldset className="min-w-0 space-y-2 rounded border border-border p-3">
      <legend className="px-1 text-sm font-medium">Your choices for this request</legend>
      <label className="flex min-w-0 items-start gap-2 text-sm"><input id="ask-consent-ai" type="checkbox" className="mt-1 h-4 w-4 shrink-0" checked={draft.aiProcessing} disabled={disabled || (!aiAvailable && !draft.aiProcessing)} onChange={e => patch({ aiProcessing: e.target.checked })} aria-describedby="hint-consent-ai err-consent-ai" />
        <span className="min-w-0">Let the local mock model choose and label evidence<span id="hint-consent-ai" className="block text-xs text-muted">{aiAvailable ? "A deterministic offline model that runs on this server. It selects among retrieved items and server templates; it writes no free text. Nothing leaves this machine and no external provider exists." : "Unavailable: this server runs without any model (NO_AI). Answers are deterministic evidence-only."}</span></span></label>
      <p id="err-consent-ai" data-testid="err-consent-ai" className={err(problems, "consent-ai") ? "text-sm text-warn" : "sr-only"}>{err(problems, "consent-ai") ?? ""}</p>
      <label className="flex min-w-0 items-start gap-2 text-sm"><input id="ask-consent-alerts" type="checkbox" className="mt-1 h-4 w-4 shrink-0" checked={draft.workspaceAlerts} disabled={disabled || (!draft.workspaceAlerts && (draft.mode !== "MONITOR" || !alertsAvailable))} onChange={e => patch({ workspaceAlerts: e.target.checked })} aria-describedby="hint-consent-alerts err-consent-alerts" />
        <span className="min-w-0">Allow reading the fixture workspace&apos;s alerts (read-only)<span id="hint-consent-alerts" className="block text-xs text-muted">{alertsAvailable ? "Monitor mode only. Reads the single disposable fixture workspace bound on the server; this is not your account and nothing is changed, acknowledged or sent." : "Unavailable: the optional alerts capability or its bound disposable fixture workspace is not enabled."}</span></span></label>
      <p id="err-consent-alerts" data-testid="err-consent-alerts" className={err(problems, "consent-alerts") ? "text-sm text-warn" : "sr-only"}>{err(problems, "consent-alerts") ?? ""}</p>
      <label className="flex min-w-0 items-start gap-2 text-sm"><input id="ask-retain" type="checkbox" className="mt-1 h-4 w-4 shrink-0" checked={draft.retainSession} disabled={disabled} onChange={e => patch({ retainSession: e.target.checked })} aria-describedby="hint-retain" />
        <span className="min-w-0">Keep the compiled plan on the server until it expires<span id="hint-retain" className="block text-xs text-muted">Needed to re-check citations after the answer. Uncheck to have the server delete the plan right after the first answer. You can also delete it yourself at any time. Neither stores your question or notes in readable form.</span></span></label>
    </fieldset>
    <div className="flex flex-wrap items-center gap-3">
      <button type="submit" className={primary} disabled={disabled || busy || offline} aria-describedby="submit-note">{busy ? "Building plan…" : "Build plan"}</button>
      <button type="button" className={btn} disabled={disabled} onClick={reset}>Clear form</button>
      <p id="submit-note" className="text-xs text-muted">Building a plan runs nothing and sends nothing but this form to this app&apos;s own server. {offline ? "You are offline." : "You review the plan before it is executed."}</p>
    </div>
  </form>;
}
