"use client";
import Link from "next/link";
import type { Capabilities, Usage } from "@/lib/assistant/contract";
import { TOOL_LABEL, reason, words } from "@/lib/assistant/text";
import type { CapsStatus, Slot } from "./useAssistant";
import { Chip, KV, Mono, Section, Utc, btn } from "./ui";

const V2 = process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1";
/** The assistant is optional: these links are always shown and always work, because they are the existing deterministic workstation. */
export function FallbackLinks({ prominent }: { prominent?: boolean }) {
  return <nav aria-label="Deterministic workstation" className={prominent ? "rounded border-2 border-border-strong p-3" : ""} data-testid="fallback-links">
    <p className="mb-2 text-sm">{prominent ? "Everything below works without the assistant. Use the deterministic workstation:" : "Prefer no AI? The deterministic workstation needs no assistant:"}</p>
    <ul className="flex min-w-0 flex-wrap gap-2">
      <li><Link className={`${btn} inline-flex items-center`} href="/">Market leaderboard</Link></li>
      {V2 && <li><Link className={`${btn} inline-flex items-center`} href="/#advanced-screener">Advanced screen</Link></li>}
      <li><Link className={`${btn} inline-flex items-center`} href="/sectors">Sectors</Link></li>
      <li><Link className={`${btn} inline-flex items-center`} href="/compare">Compare</Link></li>
      <li><Link className={`${btn} inline-flex items-center`} href="/docs">Methodology</Link></li>
    </ul></nav>;
}

/** Always visible, in every state including errors: what runs, where, and what does not. */
export function StatusBanner({ status, caps, online }: { status: CapsStatus; caps: Capabilities | null; online: boolean }) {
  const mode = status === "ready" || caps ? caps?.ai_mode : null;
  return <div className="space-y-2" data-testid="status-banner">
    <p role="note" className="break-words rounded border-2 border-warn p-3 text-sm font-semibold text-warn">Optional research assistant over SYNTHETIC fixtures. It retrieves and labels evidence; it is not investment advice, a recommendation, a forecast or a probability. No external AI provider is active and none can be configured here.</p>
    <p className="flex min-w-0 flex-wrap gap-2" data-testid="status-chips">
      <Chip tone="warn" testId="synthetic-label">SYNTHETIC FIXTURES</Chip>
      <Chip testId="ai-status">{status === "denied" ? "Assistant: OFF" : mode === "MOCK" ? "Local mock model (deterministic, offline)" : mode === "NO_AI" ? "No AI: evidence-only" : status === "loading" ? "Assistant: checking…" : "Assistant: status unknown"}</Chip>
      <Chip testId="provider-status">External providers: OFF</Chip>
      <Chip tone={online ? "plain" : "bad"}>{online ? "Online" : "Offline"}</Chip>
    </p>
  </div>;
}

export function CapabilityPanel({ caps }: { caps: Capabilities }) {
  const monitor = caps.modes.find(m => m.mode === "MONITOR");
  return <Section id="ask-capabilities" title="What this assistant can and cannot do" hint="Read from the server's capability report, not assumed.">
    <ul className="list-disc space-y-1 pl-5 text-sm">
      <li>It turns your question into an inspectable <strong>plan</strong> of typed, read-only operations. You review the plan, then run it. Nothing runs before you choose to.</li>
      <li>It cannot change a score, a watchlist or an alert, send a notification, place a trade, run SQL, fetch a URL or read a file. The plan has no field for any of those.</li>
      <li>Every sentence is rendered by the server from an item it actually retrieved and rights-checked. A model, when enabled, can only pick retrieved items and fixed server templates.</li>
      <li>Documented facts, unverified reports and interpretation are labelled separately. Supporting and contradicting evidence are both shown, with coverage and what was missing.</li>
      <li>All data is a synthetic fixture. Nothing here is a real market statement, a prediction, a causal claim or a ranking by model.</li>
      <li>{monitor && !monitor.available ? `Monitor mode is unavailable here (${reason(monitor.reason_code)}).` : "Monitor mode reads existing alerts; it does not design or send alerts."} The optional tools (relationships, alerts, stored research, event studies) work only when their own phase is accepted and enabled.</li>
    </ul>
    <h3 className="text-lg font-semibold">Tools</h3>
    <ul className="grid min-w-0 gap-2 md:grid-cols-2" aria-label="Tool availability" data-testid="tool-list">
      {caps.tools.map(t => <li key={t.policy.tool_id} className="min-w-0 rounded border border-border p-3 text-sm" data-testid={`tool-${t.policy.tool_id}`}>
        <p className="font-medium break-words">{TOOL_LABEL[t.policy.tool_id]} <Chip tone={t.available ? "plain" : "warn"}>{t.available ? "Available" : "Unavailable"}</Chip></p>
        <p className="break-words text-xs text-muted"><Mono>{t.policy.tool_id}</Mono> · read-only · {t.policy.optional ? `optional (${t.policy.required_phase})` : "core"} · scope {words(t.policy.tenant_scope).toLowerCase()}</p>
        {!t.available && <p className="mt-1 break-words text-xs">Unavailable because {reason(t.state)}. Plans mark any step that needs it as unavailable instead of failing.</p>}
        <p className="mt-1 text-xs text-muted">Per request: up to {t.policy.budget.max_calls_per_request} call(s), {t.policy.budget.max_results} result(s), {t.policy.budget.timeout_ms} ms.</p>
      </li>)}
    </ul>
    <h3 className="text-lg font-semibold">Model and provider</h3>
    <KV rows={[["Mode", caps.ai_mode === "MOCK" ? "Local mock model" : "No AI (evidence-only)"], ["Provider id", <Mono key="p">{caps.provider.provider_id}</Mono>], ["Locality", words(caps.provider.locality)], ["Model version", caps.provider.model_version ?? "none"],
      ["External adapters", Object.entries(caps.provider.external_adapters).map(([k, v]) => `${k}: ${words(v)}`).join("; ") || "none"], ["Requested external provider ignored", caps.provider.requested_provider_ignored ? "Yes: a request for an external provider was ignored" : "Not applicable"]]} />
    <p className="break-words rounded border border-border-strong p-3 text-sm" data-testid="activation-blocked">External model providers are <strong>closed</strong> and cannot be turned on from this page, by a browser setting or by an environment key. A future activation would need: {caps.provider.external_activation.required_for_future_activation.join("; ") || "separate owner approval"}.</p>
    <p className="break-words rounded border border-border-strong p-3 text-sm" data-testid="auth-disclosure">This is a single-user, disposable fixture binding. It is <strong>not</strong> production authentication, and no identifier on this page proves who you are.</p>
    <details className="rounded border border-border p-3"><summary className="min-h-11 cursor-pointer py-2 text-sm font-medium">Versions and limits</summary>
      <div className="space-y-3 pt-2"><KV rows={Object.entries(caps.versions).map(([k, v]) => [words(k), <Mono key={k}>{v}</Mono>])} />
        <KV rows={[["Question length", `${caps.limits.max_question_chars} characters`], ["Notes length", `${caps.limits.max_context_notes_chars} characters`], ["Request body", `${caps.limits.max_body_bytes} bytes`], ["Tool calls per plan", String(caps.limits.max_tool_calls)], ["Plan steps", String(caps.limits.max_plan_steps)],
          ["Claims per answer", String(caps.limits.max_claims)], ["Input / output tokens", `${caps.limits.max_input_tokens} / ${caps.limits.max_output_tokens}`], ["Plan lifetime", `${caps.limits.session_ttl_seconds} s`], ["Plans held", String(caps.limits.max_sessions)], ["Requests per minute", String(caps.limits.requests_per_minute)],
          ["Requests in flight", String(caps.limits.max_in_flight)], ["Provider timeout", `${caps.limits.provider_timeout_ms} ms (${caps.limits.automatic_retries} automatic retries)`], ["Daily budget", `${caps.limits.daily_spend_cap_micros} synthetic micro-units`], ["Monthly budget", `${caps.limits.monthly_spend_cap_micros} synthetic micro-units`]]} /></div></details>
  </Section>;
}

export function PrivacyPanel({ caps }: { caps: Capabilities }) {
  return <Section id="ask-privacy" title="Privacy and retention">
    <ul className="list-disc space-y-1 pl-5 text-sm">
      <li>Your question and options go only to this app&apos;s own server over the page&apos;s own origin. No third party receives them; no external model exists.</li>
      <li>This page stores nothing in your browser: no local storage, session storage or cookies, and no history survives a reload.</li>
      <li>Free notes are checked for secrets and personal data, then discarded. They are never stored, echoed, logged or placed in an answer.</li>
      <li>You decide whether the compiled plan is kept on the server until it expires, and you can delete it at any time. Spend and rate counters are not reset by a deletion.</li>
    </ul>
    {Object.keys(caps.privacy).length > 0 && <details className="rounded border border-border p-3"><summary className="min-h-11 cursor-pointer py-2 text-sm font-medium">Server privacy statement</summary>
      <dl className="space-y-3 pt-2 text-sm">{Object.entries(caps.privacy).map(([k, v]) => <div key={k}><dt className="font-medium">{words(k)}</dt><dd><ul className="list-disc pl-5">{v.map((x, i) => <li key={i} className="break-words">{x}</li>)}</ul></dd></div>)}</dl></details>}
    <ul className="list-disc space-y-1 pl-5 text-xs text-muted">{caps.disclosures.map((d, i) => <li key={i} className="break-words">{d}</li>)}</ul>
  </Section>;
}

export function UsagePanel({ usage, limits, onRefresh, busy, online }: { usage: Slot<Usage>; limits: Capabilities["limits"]; onRefresh: () => void; busy: boolean; online: boolean }) {
  const u = usage.data;
  const pct = (spent: number, reserved: number, cap: number) => (cap > 0 ? `${Math.min(100, Math.round(((spent + reserved) / cap) * 100))}%` : "n/a");
  return <Section id="ask-usage" title="Usage and limits" hint="Spend is in SYNTHETIC micro-units: it is a budget mechanism for the mock model, not money.">
    <div className="flex flex-wrap items-center gap-3"><button type="button" className={btn} onClick={onRefresh} disabled={busy || !online}>{busy ? "Refreshing…" : "Refresh usage"}</button>
      {usage.stale && <Chip tone="warn" testId="usage-stale">STALE: last refresh failed</Chip>}</div>
    {usage.error && <p role="status" className="break-words text-sm text-warn" data-testid="usage-error">{usage.error.text}</p>}
    {!u ? <p className="text-sm" data-testid="usage-empty">{usage.phase === "loading" ? "Loading usage…" : "No usage loaded yet."}</p> : <>
      <KV rows={[["Today", `${u.spend.day_spent} spent + ${u.spend.day_reserved} reserved of ${u.spend.day_cap} (${pct(u.spend.day_spent, u.spend.day_reserved, u.spend.day_cap)})`], ["This month", `${u.spend.month_spent} spent + ${u.spend.month_reserved} reserved of ${u.spend.month_cap} (${pct(u.spend.month_spent, u.spend.month_reserved, u.spend.month_cap)})`],
        ["Requests in the last minute", `${u.requests_last_minute} of ${limits.requests_per_minute}`], ["In flight", `${u.in_flight} of ${limits.max_in_flight}`], ["Plans held", `${u.active_sessions} of ${limits.max_sessions}`]]} />
      <p className="text-xs text-muted">The server stores no prompts or source text in its usage records.</p>
      {u.recent.length === 0 ? <p className="text-sm">No requests recorded yet.</p> : <ul className="space-y-2" aria-label="Recent usage" data-testid="usage-recent">{u.recent.slice(0, 8).map(r => <li key={r.usage_id} className="min-w-0 rounded border border-border p-2 text-xs">
        <span className="font-medium">{words(r.kind)}</span> · {words(r.status)} · {r.ai_mode === "MOCK" ? "mock model" : "no AI"} · <Utc value={r.at} /> · {r.tool_calls} tool call(s), {r.evidence_items} item(s), {r.claims} claim(s), cost {r.cost_micros} micro-units</li>)}</ul>}</>}
  </Section>;
}
