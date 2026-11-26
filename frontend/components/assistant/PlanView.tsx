"use client";
import type { ReactNode } from "react";
import type { Json, PlanResponse, PlanStep } from "@/lib/assistant/contract";
import { TOOL_LABEL, reason, words } from "@/lib/assistant/text";
import type { PlanState } from "./useAssistant";
import { Chip, KV, Mono, Section, Utc, btn, primary } from "./ui";

const isObj = (v: Json | undefined): v is { [k: string]: Json } => v !== null && v !== undefined && typeof v === "object" && !Array.isArray(v);
const scalar = (v: Json | undefined): string => (v === null || v === undefined ? "none" : Array.isArray(v) ? v.map(scalar).join(", ") || "none" : typeof v === "object" ? JSON.stringify(v) : String(v));
const OPS: Record<string, string> = { eq: "equals", in: "is one of", gte: "is at least", lte: "is at most", between: "is between", is_missing: "is missing", is_valid: "has a valid value", and: "ALL of", or: "ANY of", not: "NONE of" };

/** The typed P08 screen rule as readable text. Pure data: no operator is evaluated here and nothing is linked. */
function RuleNode({ node, depth = 0 }: { node: Json | undefined; depth?: number }) {
  if (!isObj(node) || depth > 8) return <span>unreadable rule</span>;
  if (node.kind === "group") {
    const kids = Array.isArray(node.children) ? node.children : [];
    return <div><span className="font-medium">{OPS[String(node.op)] ?? String(node.op)}</span> of these:<ul className="list-disc pl-5">{kids.map((k, i) => <li key={i} className="break-words"><RuleNode node={k} depth={depth + 1} /></li>)}</ul></div>;
  }
  return <span className="break-words"><Mono>{scalar(node.field)}</Mono> {OPS[String(node.op)] ?? String(node.op)}{node.value !== undefined ? ` ${scalar(node.value)}` : ""}{node.unit ? ` (${scalar(node.unit)})` : ""}</span>;
}
function Args({ step }: { step: PlanStep }) {
  const a = step.args, rows: [string, ReactNode][] = [];
  const add = (k: string, label: string, render?: (v: Json) => ReactNode) => { if (k in a) rows.push([label, render ? render(a[k]) : <span key={k} className="break-words">{scalar(a[k])}</span>]); };
  add("scan_run_id", "Scan generation", v => <Mono key="r">{scalar(v)}</Mono>); add("manifest_sha256", "Manifest hash", v => <Mono key="m">{scalar(v)}</Mono>);
  add("listing_ids", "Listings"); add("from_step", "Listings taken from step"); add("from_limit", "Listings taken (max)"); add("listing_id", "Listing"); add("issuer_id", "Issuer"); add("consolidation", "Consolidation");
  add("as_known_at", "Known at or before", v => <Utc key="k" value={String(v)} />); add("as_of", "As of", v => <Utc key="o" value={String(v)} />); add("source_priorities", "Source priorities"); add("max_documents", "Max documents"); add("max_results", "Max results");
  add("entity_id", "Entity"); add("max_hops", "Max hops"); add("max_nodes", "Max nodes"); add("status", "Alert status"); add("limit", "Max alerts"); add("experiment_id", "Stored result");
  const screen = isObj(a.screen) ? a.screen : null;
  return <div className="space-y-2">
    <KV rows={rows} />
    {screen && <div className="rounded border border-border p-2 text-sm" data-testid="screen-rule"><p className="font-medium">Screen rule (typed, read-only)</p>
      <div>Match <RuleNode node={screen.root} /></div>
      <p>Sort: {Array.isArray(screen.sort) ? screen.sort.map(s => isObj(s) ? `${scalar(s.field)} ${scalar(s.direction)}` : "").join(", ") : "none"} · Columns: {scalar(screen.columns)} · Limit {scalar(screen.limit)} · Rank scope {scalar(screen.rank_scope)}</p></div>}
    <details className="text-xs"><summary className="min-h-11 cursor-pointer py-2">Raw typed arguments (read-only)</summary><pre className="max-w-full overflow-x-auto whitespace-pre-wrap break-all rounded border border-border p-2" tabIndex={0} aria-label={`Raw arguments of step ${step.step_id}`}>{JSON.stringify(a, null, 2)}</pre></details>
  </div>;
}

export default function PlanView({ plan, onRun, onDelete, onDiscard, running, deleting, online, answered }: { plan: PlanState; onRun: () => void; onDelete: () => void; onDiscard: () => void; running: boolean; deleting: boolean; online: boolean; answered: boolean }) {
  const p: PlanResponse | null = plan.data;
  if (plan.phase === "idle") return null;
  if (plan.phase === "loading") return <Section id="ask-plan" title="Plan"><p role="status" data-testid="plan-loading">Building the plan on the server… Nothing is executed.</p></Section>;
  if (!p) return <Section id="ask-plan" title="Plan"><p className="break-words text-sm text-warn" data-testid="plan-error">{plan.error?.text ?? "The plan could not be built."} Nothing was run.</p></Section>;
  const eligible = p.plan.steps.filter(s => s.eligibility.state === "ELIGIBLE").length, unavailable = p.plan.steps.length - eligible;
  const blocked = plan.spent || plan.stale || !online || running || deleting || eligible === 0;
  return <Section id="ask-plan" title="Plan: review before running" hint="This is exactly what the server will execute. It cannot be edited here, only run or discarded.">
    <div className="flex flex-wrap gap-2"><Chip testId="plan-readonly">READ-ONLY</Chip><Chip testId="plan-pin-state" tone={p.pins.state === "PINNED" ? "plain" : "warn"}>{p.pins.state === "PINNED" ? "Generation pinned" : "No generation pinned"}</Chip>
      <Chip>{p.ai_mode === "MOCK" ? (p.ai_consented ? "Local mock model: ON" : "Local mock model: not chosen") : "No AI"}</Chip>{plan.spent && <Chip tone="warn">Already run: build a new plan to run again</Chip>}{plan.stale && <Chip tone="bad" testId="plan-stale">STALE: not re-verified</Chip>}</div>
    {plan.stale && <p role="status" className="break-words rounded border border-warn p-3 text-sm text-warn" data-testid="plan-stale-note">The connection or a reload failed after this plan was built, so the server&apos;s state is unconfirmed. Running is disabled until you build a new plan.</p>}
    <KV rows={[["Mode", words(p.plan.mode)], ["Intent", words(p.plan.intent)], ["Plan id", <Mono key="p">{p.plan_id}</Mono>], ["Session id", <Mono key="s">{p.session_id}</Mono>], ["Plan hash", <Mono key="h">{p.plan_hash}</Mono>], ["Created", <Utc key="c" value={p.created_at} />], ["Expires", <Utc key="e" value={p.expires_at} />],
      ["Kept on server", p.retain_session ? "Yes, until it expires or you delete it" : "No: deleted right after the first answer"], ["Free notes", p.notes_received ? "Received, checked and discarded. Not stored, echoed or used." : "None provided"], ["Analyst preferences (reference only)", `horizon ${p.plan.preferences.horizon ? words(p.plan.preferences.horizon).toLowerCase() : "none"}; risk emphasis ${p.plan.preferences.risk_emphasis ? words(p.plan.preferences.risk_emphasis).toLowerCase() : "none"}`], ["Source priorities (see tool arguments)", p.plan.preferences.source_priorities.length ? p.plan.preferences.source_priorities.map(x => words(x)).join(", ") : "None"], ["Tool-call cap", `${p.plan.steps.length} step(s) of at most ${p.plan.max_tool_calls}`]]} />
    <p className="break-words text-sm text-muted" data-testid="plan-context-limit">Horizon and risk emphasis are recorded for reference only. They do not change retrieval arguments or mock ordering. Source priorities apply only where shown in document-tool arguments.</p>
    <h3 className="text-lg font-semibold">Pinned data provenance</h3>
    {p.pins.state === "PINNED" ? <KV rows={[["Scan run", <Mono key="r">{p.pins.scan_run_id}</Mono>], ["Manifest hash", <Mono key="m">{p.pins.manifest_sha256}</Mono>], ["Published", <Utc key="pu" value={p.pins.published_at} />], ["Session date (exchange-local)", p.pins.as_of_session_date ?? "not provided"], ["Scoring method", p.pins.method_version ?? "not provided"], ["Evidence cutoff (UTC)", <Utc key="cu" value={p.pins.context_cutoff} />]]} />
      : <p className="break-words text-sm text-warn" data-testid="pins-unavailable">No complete scan generation could be pinned at this cutoff ({p.pins.context_cutoff}). Steps that need one are unavailable and the answer will say so.</p>}
    <h3 className="text-lg font-semibold">Assumptions</h3>
    <ul className="list-disc space-y-1 pl-5 text-sm" data-testid="plan-assumptions">{p.plan.assumptions.map((a, i) => <li key={i} className="break-words">{a}</li>)}</ul>
    <h3 className="text-lg font-semibold">Resolved securities</h3>
    {p.plan.identities.length === 0 && p.plan.unresolved_references.length === 0 ? <p className="text-sm">No named securities in this plan.</p> : <ul className="space-y-1 text-sm" data-testid="plan-identities">
      {p.plan.identities.map((i, k) => <li key={k} className="break-words"><Mono>{i.reference}</Mono>: {i.state === "RESOLVED" ? <>resolved to listing <Mono>{i.listing_id ?? "?"}</Mono>, issuer <Mono>{i.issuer_id ?? "?"}</Mono>, instrument <Mono>{i.instrument_id ?? "?"}</Mono></> : <Chip tone="warn">UNRESOLVED: not guessed</Chip>}</li>)}
      {p.plan.unresolved_references.map(r => <li key={r} className="break-words"><Mono>{r}</Mono>: <Chip tone="warn">UNRESOLVED: not guessed</Chip></li>)}</ul>}
    <h3 className="text-lg font-semibold">Steps ({eligible} eligible{unavailable ? `, ${unavailable} unavailable` : ""})</h3>
    <ol className="space-y-3" aria-label="Plan steps" data-testid="plan-steps">{p.plan.steps.map(s => <li key={s.step_id} id={`step-${s.step_id}`} data-testid={`step-${s.step_id}`} className="min-w-0 space-y-2 rounded border border-border p-3">
      <p className="font-medium break-words">{s.step_id}. {TOOL_LABEL[s.tool]} <Chip tone={s.eligibility.state === "ELIGIBLE" ? "plain" : "warn"}>{s.eligibility.state === "ELIGIBLE" ? "Eligible" : `Unavailable: ${reason(s.eligibility.reason_code)}`}</Chip></p>
      <p className="break-words text-sm">Why: {s.reason}</p>
      <p className="break-words text-xs text-muted"><Mono>{s.tool}</Mono> · read-only · up to {s.limits.max_results} result(s), {s.limits.timeout_ms} ms · rights checked on each use: {s.right_requirements.map(r => `${words(r.operation)} (${r.asset_field})`).join(", ") || "none declared"}</p>
      <Args step={s} /></li>)}</ol>
    <h3 className="text-lg font-semibold">Capabilities for this plan</h3>
    <ul className="grid min-w-0 gap-1 text-sm md:grid-cols-2" aria-label="Plan capabilities">{p.plan.available_capabilities.map(c => <li key={c.tool_id} className="break-words">{TOOL_LABEL[c.tool_id]}: {c.available ? "available" : <span className="text-warn">unavailable ({reason(c.reason_code)})</span>}</li>)}</ul>
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" className={primary} disabled={blocked} onClick={onRun} data-testid="run-plan" aria-describedby="run-note">{running ? "Running…" : "Run this plan (read-only)"}</button>
      <button type="button" className={btn} disabled={deleting || running || !online || (plan.spent && !p.retain_session)} onClick={onDelete} data-testid="delete-plan">{deleting ? "Deleting…" : "Delete plan from the server"}</button>
      <button type="button" className={btn} disabled={running || deleting} onClick={onDiscard}>Discard plan</button>
    </div>
    <p id="run-note" className="break-words text-xs text-muted" data-testid="run-note">{eligible === 0 ? "No step is eligible, so there is nothing to run." : plan.spent ? "This plan was already run on this page; build a new plan to run again." : answered ? "Answered." : "Running executes only the steps above, read-only, within the stated limits. No score, watchlist or alert changes and nothing is sent."}</p>
  </Section>;
}
