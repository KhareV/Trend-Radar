"use client";

import { useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { askCopilot, fetchCopilotStatus, type CopilotAnswer, type CopilotMode, type CopilotStatus } from "@/lib/copilot";

const MODES: Array<{ id: CopilotMode; label: string; help: string; example: string }> = [
  { id: "discover", label: "Discover", help: "Find stocks that match what you describe.", example: "Find stocks with strong momentum and a passing trend template in the pharma sector." },
  { id: "investigate", label: "Investigate", help: "Look into named stocks or a theme.", example: "Compare BEL and HAL using their saved technical scores." },
  { id: "explain", label: "Explain", help: "Why a stock looks the way it does, and what contradicts it.", example: "Why is HFCL ranked where it is, and what weakens the case?" },
  { id: "monitor", label: "Monitor", help: "What deserves attention among stocks you name.", example: "Which of RELIANCE, TCS and INFY look weakest technically right now?" },
];
const SETUP: Record<string, { text: string; command?: string }> = {
  AI_NOT_CONFIGURED: { text: "The AI assistant is not set up yet. It uses Groq, a third-party AI service, and needs a free Groq account key. In the terminal run:", command: "./trendradar ai setup" },
  AI_DATA_NOT_AUTHORIZED: { text: "One more step is needed before anything is sent to Groq. In the terminal run:", command: "./trendradar ai allow-data --confirm" },
  AI_DISABLED: { text: "The AI assistant is switched off in your settings." },
  AI_CONFIG_UNSAFE: { text: "The stored key file is not safe to use. In the terminal run:", command: "./trendradar ai setup" },
};
const WRAP = "min-w-0 break-words [overflow-wrap:anywhere]";

function Sources({ sources }: { sources: CopilotAnswer["findings"][number]["sources"] }) {
  return (
    <ul className={`mt-1 flex flex-wrap gap-1.5 text-xs text-muted ${WRAP}`} aria-label="Sources">
      {sources.map(s => <li key={s.ref} className={`rounded border border-border px-1.5 py-0.5 ${WRAP}`}><span className="font-mono">{s.ref}</span> {s.tool.replace(/_/g, " ")}{s.field ? ` · ${s.field.replace(/_/g, " ")}` : ""}{s.value != null && s.value !== "" ? ` = ${String(s.value)}` : ""}</li>)}
    </ul>
  );
}

export default function AskClient() {
  const [status, setStatus] = useState<CopilotStatus | null>(null);
  const [mode, setMode] = useState<CopilotMode>("investigate");
  const [question, setQuestion] = useState("");
  const [context, setContext] = useState("");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<CopilotAnswer | null>(null);
  const [error, setError] = useState<false | "network" | "server">(false);
  const [asked, setAsked] = useState<{ question: string; mode: CopilotMode } | null>(null);
  const resultRef = useRef<HTMLDivElement>(null);
  const qid = useId();
  const cid = useId();

  const checkStatus = () => fetchCopilotStatus().then(setStatus).catch(() => setStatus({ state: "UNREACHABLE", message: "TrendRadar could not check the assistant." }));
  useEffect(() => {
    checkStatus();
    const again = () => { if (document.visibilityState === "visible") checkStatus(); };       // after running the terminal setup and coming back, the page notices
    document.addEventListener("visibilitychange", again); window.addEventListener("focus", again);
    return () => { document.removeEventListener("visibilitychange", again); window.removeEventListener("focus", again); };
  }, []);
  useEffect(() => { if (answer || error) resultRef.current?.focus(); }, [answer, error]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy || !question.trim()) return;
    setBusy(true); setError(false); setAnswer(null); setAsked({ question: question.trim(), mode });
    try { setAnswer(await askCopilot(question.trim(), context, mode)); } catch (err) { setError(err instanceof Error && /^ask (4|5)\d\d$/.test(err.message) ? "server" : "network"); } finally { setBusy(false); }
  }
  const ready = status?.state === "READY";
  const current = MODES.find(m => m.id === mode)!;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Ask TrendRadar</h1>
        <p className="mt-0.5 text-sm text-muted">Questions answered from your saved NSE scan. Each finding lists its sources. It cannot trade, change a score or invent news.</p>
      </div>

      {status && !ready && (
        <div id="ask-status" role="status" className="rounded-lg border border-border bg-surface p-4 text-sm">
          <p className="font-medium">{status.state === "UNREACHABLE" ? "Assistant status unavailable" : "The assistant is not ready"}</p>
          <p className="mt-1 text-muted">{SETUP[status.state]?.text ?? status.message}</p>
          {SETUP[status.state]?.command && <p className="mt-2"><code className="select-all rounded border border-border bg-bg px-2 py-1 font-mono text-xs">{SETUP[status.state].command}</code></p>}
          <p className="mt-2 text-xs text-muted">Everything else in TrendRadar works without it. <Link href="/docs#ai" className="underline">What is sent to Groq</Link></p>
          <button type="button" onClick={() => { checkStatus(); }} className="mt-2 min-h-11 rounded border border-border px-3 text-xs">Check again</button>
        </div>
      )}

      {status?.providers && (
        <details className="rounded-lg border border-border bg-surface p-3 text-sm">
          <summary className="cursor-pointer font-medium">AI providers (free tiers only)</summary>
          <ul className="mt-2 space-y-2">
            {status.providers.map(p => (
              <li key={p.provider} className={`min-w-0 break-words [overflow-wrap:anywhere] ${p.automatic ? "" : "text-muted"}`}>
                <span className="font-medium">{p.label}</span>: {p.state.replace(/_/g, " ").toLowerCase()}
                <span className="block text-xs text-muted">{p.reason}{p.usage_today && p.usage_today.requests > 0 ? ` · today: ${p.usage_today.requests} requests` : ""}</span>
              </li>))}
          </ul>
          <p className="mt-2 text-xs text-muted">Nothing is ever paid for. A provider is used only with its own key, its own permission to receive summaries, and your confirmation that the account has no billing. Simple lookups (a stock&apos;s score, top 5 by score) are answered locally without any AI.</p>
        </details>
      )}
      <form onSubmit={submit} className="space-y-4" aria-describedby="ask-note">
        <fieldset>
          <legend className="text-sm font-medium">What do you want to do?</legend>
          <div className="mt-2 flex flex-wrap gap-2" role="radiogroup" aria-label="Mode">
            {MODES.map(m => (
              <label key={m.id} className={`inline-flex min-h-11 cursor-pointer items-center rounded-lg border px-3 text-sm focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent ${mode === m.id ? "border-accent bg-accent/10 text-accent" : "border-border text-text-dim"}`}>
                <input type="radio" name="mode" value={m.id} checked={mode === m.id} onChange={() => setMode(m.id)} className="sr-only" />{m.label}
              </label>))}
          </div>
          <p className="mt-2 text-xs text-muted">{current.help}</p>
        </fieldset>
        <div>
          <label htmlFor={qid} className="text-sm font-medium">Your question</label>
          <textarea id={qid} value={question} onChange={e => setQuestion(e.target.value)} maxLength={600} rows={3} placeholder="Type your question"
            onKeyDown={e => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && ready) submit(e as unknown as React.FormEvent); }}
            className="mt-1 w-full rounded-lg border border-border bg-bg p-3 text-sm" />
          <button type="button" onClick={() => setQuestion(current.example)} className="mt-1 text-xs text-muted underline">Use an example</button><span className="ml-3 text-xs text-muted">Ctrl or ⌘ + Enter to ask</span>
        </div>
        <div>
          <label htmlFor={cid} className="text-sm font-medium">Extra context <span className="font-normal text-muted">(optional: your own notes or constraints; treated as unverified)</span></label>
          <textarea id={cid} value={context} onChange={e => setContext(e.target.value)} maxLength={1000} rows={2} className="mt-1 w-full rounded-lg border border-border bg-bg p-3 text-sm" />
        </div>
        <p id="ask-note" className="text-xs text-muted">Your question and short summaries of your scan (scores, prices, sector counts) are sent to Groq. Do not type passwords, keys or personal details.</p>
        <button type="submit" disabled={busy || !ready || !question.trim()} aria-describedby={!ready ? "ask-status" : undefined} className="min-h-11 rounded-lg bg-accent px-5 text-sm font-medium text-bg disabled:opacity-50">{busy ? "Working…" : "Ask"}</button>
      </form>

      <div ref={resultRef} tabIndex={-1} role="region" aria-label="Answer" aria-live="polite" className="space-y-4 outline-none">
        {busy && <p className="text-sm text-muted">Reading your scan and asking the model. This can take up to a minute.</p>}
        {error && <p className="rounded-lg border border-bear/30 bg-bear/5 p-4 text-sm text-bear">{error === "server" ? "TrendRadar refused or could not handle the question. Nothing was answered. Try again; if it keeps happening, restart TrendRadar." : "The question could not be sent. Check that TrendRadar is running and try again."}</p>}
        {answer && answer.status !== "OK" && (
          <div className="rounded-lg border border-border bg-surface p-4 text-sm">
            <p className="font-medium">{answer.status === "AI_RATE_LIMITED" ? "The free AI quota is used up for now" : "No answer was produced"}</p>
            <p className={`mt-1 text-muted ${WRAP}`}>{answer.message ?? SETUP[answer.status]?.text}</p>
            {SETUP[answer.status]?.command && <p className="mt-2"><code className="select-all rounded border border-border bg-bg px-2 py-1 font-mono text-xs">{SETUP[answer.status].command}</code></p>}
          </div>
        )}
        {answer && answer.status === "OK" && (
          <article className="space-y-4">
            {asked && <p className={`text-xs text-muted ${WRAP}`}>You asked ({MODES.find(m => m.id === asked.mode)?.label}): {asked.question}</p>}
            {answer.data_as_of && <p className="text-xs text-muted">Your scan: data as of {answer.data_as_of.session} close{answer.data_as_of.age_days != null && answer.data_as_of.age_days > 1 ? ` (${answer.data_as_of.age_days} days old)` : ""}. Prices are provider-adjusted closes, not live quotes.</p>}
            <section aria-label="Facts from your scan">
              <h2 className="text-lg font-semibold">Facts from your scan</h2>
              {answer.findings.length === 0 ? <p className="mt-1 text-sm text-muted">The assistant did not cite any fact from your scan, so there are no facts to show.</p> : (
                <>
                  <p className="mt-1 text-xs text-muted">Each line is written by TrendRadar from the saved value it cites, not by the AI.</p>
                  <ul className="mt-2 space-y-3">{answer.findings.map((c, i) => <li key={i} className="rounded-lg border border-border p-3 text-sm"><p className={WRAP}>{c.text}</p><Sources sources={c.sources} /></li>)}</ul>
                </>)}
            </section>
            {(answer.news?.length ?? 0) > 0 && (
              <section aria-label="Third-party news"><h2 className="text-lg font-semibold">Third-party news <span className="text-sm font-normal text-muted">(unverified: not facts from your scan)</span></h2>
                <ul className="mt-2 space-y-2">{answer.news!.map((n, i) => (
                  <li key={i} className={`rounded-lg border border-border p-3 text-sm ${WRAP}`}><p>{n.headline}</p>
                    <p className="mt-1 text-xs text-muted">{n.publisher ?? "Unknown publisher"}{n.published_at ? ` · ${n.published_at}` : ""}{n.issuer ? ` · ${n.issuer}` : ""} · {n.verification.replace(/_/g, " ").toLowerCase()}{n.url ? ` · ${n.url}` : ""}</p></li>))}
                </ul></section>)}
            {answer.summary && <section aria-label="Model summary"><h2 className="text-lg font-semibold">The assistant&apos;s summary <span className="text-sm font-normal text-muted">(its own words: unverified)</span></h2><p className={`mt-1 text-sm ${WRAP}`}>{answer.summary}</p></section>}
            {answer.interpretation.length > 0 && (
              <section aria-label="Model interpretation"><h2 className="text-lg font-semibold">Interpretation <span className="text-sm font-normal text-muted">(the assistant&apos;s reasoning: unverified)</span></h2>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{answer.interpretation.map((t, i) => <li key={i} className={WRAP}>{t}</li>)}</ul></section>)}
            {answer.gaps.length > 0 && (
              <section aria-label="What is unknown"><h2 className="text-lg font-semibold">What is unknown <span className="text-sm font-normal text-muted">(unverified)</span></h2>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-muted">{answer.gaps.map((t, i) => <li key={i} className={WRAP}>{t}</li>)}</ul></section>)}
            {((answer.findings_not_shown ?? 0) > 0 || (answer.prose_removed ?? 0) > 0) && <p className="text-xs text-muted">{answer.findings_not_shown ? `${answer.findings_not_shown} citation${answer.findings_not_shown === 1 ? "" : "s"} could not be matched to your data and ${answer.findings_not_shown === 1 ? "was" : "were"} left out. ` : ""}{answer.prose_removed ? `${answer.prose_removed} sentence${answer.prose_removed === 1 ? "" : "s"} of the assistant's own text were removed because they contained a link, a figure not in your data, or instruction-like text.` : ""}</p>}
            <p className="text-xs text-muted">{answer.disclaimer}</p>
            <p className="text-xs text-muted">{answer.provider === "local"
              ? "Answered directly from your saved scan: no AI model was used and no quota was spent."
              : <>Model: {answer.model}{answer.provider ? ` (${answer.provider})` : ""} · {answer.usage?.requests ?? 0} request{answer.usage?.requests === 1 ? "" : "s"}, {(answer.usage?.input_tokens ?? 0) + (answer.usage?.output_tokens ?? 0)} tokens.{answer.cached ? " Repeat question: no quota was spent." : ""}{(answer.providers_tried?.filter(t => t.state.startsWith("AI_")).length ?? 0) > 0 ? ` Tried first: ${answer.providers_tried!.filter(t => t.state.startsWith("AI_")).map(t => t.provider).join(", ")}.` : ""}</>}</p>
          </article>)}
      </div>
    </div>
  );
}
