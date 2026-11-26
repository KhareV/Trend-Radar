"use client";
import { useEffect, useState } from "react";
import { MonitorApiError, call, parseEvaluate, type EvaluateResult } from "@/lib/monitor/api";
import { randomId } from "@/lib/monitor/state";
import type { RuleJson } from "@/lib/monitor/types";
import { Badge, Live, Section, Status, accessText, applied, btn, capLists, failureText, field, useLocal, words, type Access, useMessage } from "./ui";

const CRITERIA = ["trend_template", "vcp", "above_ma50", "above_ma200", "trend_template_fails", "close_below_ma50", "close_below_ma200"];
const KINDS = [["LEVEL", "A score or rank level"], ["SCORE_CHANGE", "A score or rank change between two generations"], ["RULE_STATE", "A setup criterion changes status"], ["RISK_CHANGE", "Liquidity or volatility change"],
  ["FACTOR_STATUS", "A factor’s data status changes"], ["CATALYST_WITHIN", "A dated catalyst is within N days"], ["CATALYST_CHANGE", "A catalyst is rescheduled, cancelled or confirmed"], ["CONTEXT_EVENT", "A new event from an official source"]] as const;

export function describe(r: RuleJson): string {
  const c = r.condition as Record<string, unknown>;
  switch (c.kind) {
    case "LEVEL": return `${words(String(c.metric))} ${c.op === "GTE" ? "at or above" : "at or below"} ${c.level}`;
    case "SCORE_CHANGE": return `${words(String(c.metric))} ${String(c.direction).toLowerCase()} by at least ${c.min_abs_change}`;
    case "RULE_STATE": return `setup criterion ${c.criterion_id} becomes ${words(String(c.to))}`;
    case "RISK_CHANGE": return `${words(String(c.metric))} ${String(c.direction).toLowerCase()}s by at least ${c.min_pct}%`;
    case "FACTOR_STATUS": return `factor ${c.factor_id} becomes ${String(c.to).toLowerCase()}`;
    case "CATALYST_WITHIN": return `a ${String(c.min_confidence ?? "ESTIMATED").toLowerCase()}-or-better catalyst within ${c.days} days`;
    case "CATALYST_CHANGE": return `a catalyst is ${(c.changes as string[]).map(x => x.toLowerCase()).join(" or ")}`;
    default: return "a new official event";
  }
}

export default function Rules({ selected, online, keyValue, access, onEvaluated }: { selected: string; online: boolean; keyValue: string; access: Access; onEvaluated: (r: EvaluateResult) => void }) {
  const { store, state, readOnly } = useLocal();
  const [kind, setKind] = useState<string>("LEVEL"), [p, setP] = useState<Record<string, string>>({ metric: "composite_score", op: "GTE", level: "50", direction: "IMPROVE", min_abs_change: "5", criterion: "trend_template", to: "MET", riskMetric: "volatility_63", riskDirection: "RISE", min_pct: "20", factor: "momentum", factorTo: "STALE", days: "14", confidence: "ESTIMATED" });
  const [scope, setScope] = useState("ALL"), [first, setFirst] = useState(true), [debounce, setDebounce] = useState(0), [cooldown, setCooldown] = useState(0), [rearm, setRearm] = useState("ON_STATE_CHANGE"), [mode, setMode] = useState("IN_APP");
  const [changes, setChanges] = useState<string[]>(["RESCHEDULED", "CANCELLED"]), [message, setMessage] = useMessage(), [busy, setBusy] = useState(false), [result, setResult] = useState<EvaluateResult | null>(null), [problem, setProblem] = useState("");
  const list = state.lists[selected] ?? state.lists[state.default_list];
  const resolved = list.entries.filter(e => e.identity === "RESOLVED" && e.listing_id);
  useEffect(() => { setScope("ALL"); setMessage(""); setResult(null); }, [list.id, setMessage]);                              // a scope or result from another list must never carry over
  const set = (k: string) => (e: { target: { value: string } }) => setP(prev => ({ ...prev, [k]: e.target.value }));
  const rules = Object.values(state.rules).filter(r => r.watchlist_id === list.id);

  function condition(): Record<string, unknown> {
    switch (kind) {
      case "LEVEL": return { kind, metric: p.metric, op: p.op, level: Number(p.level) };
      case "SCORE_CHANGE": return { kind, metric: p.metric, direction: p.direction, min_abs_change: Number(p.min_abs_change) };
      case "RULE_STATE": return { kind, criterion_id: p.criterion, to: p.to };
      case "RISK_CHANGE": return { kind, metric: p.riskMetric, direction: p.riskDirection, min_pct: Number(p.min_pct) };
      case "FACTOR_STATUS": return { kind, factor_id: p.factor, to: p.factorTo };
      case "CATALYST_WITHIN": return { kind, days: Number(p.days), min_confidence: p.confidence };
      case "CATALYST_CHANGE": return { kind, changes };
      default: return { kind: "CONTEXT_EVENT" };
    }
  }
  function add() {
    if (kind === "CATALYST_CHANGE" && changes.length === 0) { setMessage("Tick at least one catalyst change."); return; }
    const ids = scope === "ALL" || !resolved.some(e => e.listing_id === scope) ? resolved.map(e => e.listing_id!) : [scope];
    if (!ids.length) { setMessage("Resolve at least one entry to a listing first: a rule cannot watch an unresolved ticker."); return; }
    const rule: RuleJson = { rule_id: randomId("r"), watchlist_id: list.id, listing_ids: ids, condition: condition(), first_crossing: first, debounce_sessions: debounce, cooldown_sessions: cooldown, rearm, delivery_mode: mode };
    const r = store.mutate(store.edit.putRule(rule)), a = applied(r);
    setMessage(r.ok ? `Rule added: ${describe(rule)}. It watches the ${ids.length} listing${ids.length === 1 ? "" : "s"} resolved now; entries added later need a new rule.` : a.applied ? "Browser storage is unavailable or full: the rule exists on this page only and is NOT saved." : `Rule refused (${r.detail ?? r.error}).`);
  }
  async function evaluate() {
    setBusy(true); setProblem(""); setResult(null);
    try {
      const mine = Object.values(store.getSnapshot().state.rules);
      const capped = capLists(Object.values(store.getSnapshot().state.lists).map(l => ({ watchlist_id: l.id, listing_ids: l.entries.filter(e => e.listing_id).map(e => e.listing_id!) })));
      const lists = capped.lists;
      if (capped.omitted > 0) setMessage(`${capped.omitted} listing${capped.omitted === 1 ? " was" : "s were"} left out of this evaluation: it covers at most 20 watchlists and 200 distinct listings.`);
      await call("/rules", v => v, { key: keyValue, method: "PUT", body: { rules: mine } });
      const evaluated = await call("/evaluate", parseEvaluate, { key: keyValue, method: "POST", body: { watchlists: lists, include_context: true } });
      setResult(evaluated);
      store.mutate(store.edit.settings({ last_evaluated_at: new Date().toISOString() }));
      onEvaluated(evaluated);
    } catch (error) { setProblem(failureText(error instanceof MonitorApiError ? error : null)); }
    finally { setBusy(false); }
  }
  return <Section id="rules" title="Alert rules" hint="A rule is typed data (an allowlisted condition and numbers). It contains no note, no name and no free text. A rule applies to the listings that were resolved when it was created; stocks added or matched later need a new rule.">
    <form className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2" onSubmit={e => { e.preventDefault(); add(); }}>
      <label className="flex min-w-0 flex-col gap-1 text-sm">Condition<select className={field} value={kind} onChange={e => setKind(e.target.value)}>{KINDS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select></label>
      <label className="flex min-w-0 flex-col gap-1 text-sm">Applies to<select className={field} value={scope} onChange={e => setScope(e.target.value)}><option value="ALL">All {resolved.length} resolved entries of this list</option>{resolved.map(e => <option key={e.listing_id} value={e.listing_id!}>{e.ticker} ({e.listing_id})</option>)}</select></label>
      {(kind === "LEVEL" || kind === "SCORE_CHANGE") && <label className="flex min-w-0 flex-col gap-1 text-sm">Metric<select className={field} value={p.metric} onChange={set("metric")}><option value="composite_score">Composite score (legacy_v1 points)</option><option value="composite_rank">Composite rank (position; 1 is best)</option></select></label>}
      {kind === "LEVEL" && <><label className="flex min-w-0 flex-col gap-1 text-sm">Comparison<select className={field} value={p.op} onChange={set("op")}><option value="GTE">at or above</option><option value="LTE">at or below</option></select></label>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Level<input className={field} type="number" step="any" value={p.level} onChange={set("level")} required /></label></>}
      {kind === "SCORE_CHANGE" && <><label className="flex min-w-0 flex-col gap-1 text-sm">Direction<select className={field} value={p.direction} onChange={set("direction")}><option value="IMPROVE">improves</option><option value="DETERIORATE">deteriorates</option><option value="ANY">either way</option></select></label>
        <label className="flex min-w-0 flex-col gap-1 text-sm">At least (points or positions)<input className={field} type="number" min="0.0001" step="any" value={p.min_abs_change} onChange={set("min_abs_change")} required /></label></>}
      {kind === "RULE_STATE" && <><label className="flex min-w-0 flex-col gap-1 text-sm">Setup criterion<select className={field} value={p.criterion} onChange={set("criterion")}>{CRITERIA.map(c => <option key={c} value={c}>{words(c)}</option>)}</select></label>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Becomes<select className={field} value={p.to} onChange={set("to")}>{["MET", "NOT_MET", "TRIGGERED", "NOT_TRIGGERED"].map(c => <option key={c} value={c}>{words(c)}</option>)}</select></label></>}
      {kind === "RISK_CHANGE" && <><label className="flex min-w-0 flex-col gap-1 text-sm">Measure<select className={field} value={p.riskMetric} onChange={set("riskMetric")}><option value="volatility_63">63-session volatility</option><option value="average_volume_20">20-session average volume</option><option value="estimated_turnover_20">20-session estimated turnover</option></select></label>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Direction<select className={field} value={p.riskDirection} onChange={set("riskDirection")}><option value="RISE">rises</option><option value="FALL">falls</option></select></label>
        <label className="flex min-w-0 flex-col gap-1 text-sm">By at least (%)<input className={field} type="number" min="0.01" step="any" value={p.min_pct} onChange={set("min_pct")} required /></label></>}
      {kind === "FACTOR_STATUS" && <><label className="flex min-w-0 flex-col gap-1 text-sm">Factor id<input className={field} value={p.factor} pattern="[A-Za-z0-9_.:-]{1,64}" onChange={set("factor")} required /></label>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Becomes<select className={field} value={p.factorTo} onChange={set("factorTo")}>{["VALID", "MISSING", "INSUFFICIENT", "STALE", "ERROR"].map(c => <option key={c} value={c}>{c.toLowerCase()}</option>)}</select></label></>}
      {kind === "CATALYST_WITHIN" && <><label className="flex min-w-0 flex-col gap-1 text-sm">Within (days)<input className={field} type="number" min="1" max="90" value={p.days} onChange={set("days")} required /></label>
        <label className="flex min-w-0 flex-col gap-1 text-sm">Date confidence at least<select className={field} value={p.confidence} onChange={set("confidence")}><option value="ESTIMATED">estimated</option><option value="CONFIRMED">confirmed</option></select></label></>}
      {kind === "CATALYST_CHANGE" && <fieldset className="flex flex-wrap gap-3 text-sm"><legend>When a catalyst is</legend>{["RESCHEDULED", "CANCELLED", "CONFIRMED"].map(c => <label key={c} className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={changes.includes(c)} onChange={e => setChanges(prev => e.target.checked ? [...prev, c] : prev.filter(x => x !== c))} />{c.toLowerCase()}</label>)}</fieldset>}
      <label className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" checked={first} onChange={e => setFirst(e.target.checked)} />Only the first crossing (not every session it stays true)</label>
      <label className="flex min-w-0 flex-col gap-1 text-sm">Debounce (extra sessions it must hold)<input className={field} type="number" min="0" max="30" value={debounce} onChange={e => setDebounce(Number(e.target.value))} /></label>
      <label className="flex min-w-0 flex-col gap-1 text-sm">Cooldown (sessions between alerts)<input className={field} type="number" min="0" max="60" value={cooldown} onChange={e => setCooldown(Number(e.target.value))} /></label>
      <label className="flex min-w-0 flex-col gap-1 text-sm">Re-arm<select className={field} value={rearm} onChange={e => setRearm(e.target.value)}><option value="ON_STATE_CHANGE">after the condition goes false</option><option value="AFTER_COOLDOWN">after the cooldown</option></select></label>
      <label className="flex min-w-0 flex-col gap-1 text-sm">Deliver<select className={field} value={mode} onChange={e => setMode(e.target.value)}><option value="IN_APP">In this app only</option><option value="EMAIL" disabled>Email (needs consent; mock only)</option><option value="PUSH" disabled>Push (needs consent; mock only)</option><option value="WEBHOOK" disabled>Webhook (needs consent; mock only)</option></select></label>
      <div className="sm:col-span-2"><button type="submit" className={btn} disabled={readOnly}>Add rule</button></div>
    </form>
    <Live>{message}</Live>
    {rules.length === 0 ? <p className="text-sm text-muted">No rules for this watchlist yet.</p> : <ul className="space-y-2">{rules.map(r => <li key={r.rule_id} className="flex flex-wrap items-center gap-2 rounded border border-border p-3 text-sm">
      <span className="min-w-0 flex-1 break-words">{describe(r)} · {r.listing_ids.length} listing{r.listing_ids.length === 1 ? "" : "s"}{r.first_crossing ? " · first crossing" : " · every session"}{Number(r.debounce_sessions) ? ` · debounce ${r.debounce_sessions}` : ""}{Number(r.cooldown_sessions) ? ` · cooldown ${r.cooldown_sessions}` : ""}</span>
      <Badge>{String(r.delivery_mode).replace("_", " ").toLowerCase()}</Badge>
      <button type="button" className={btn} disabled={readOnly} aria-label={`Delete rule: ${describe(r)}`} onClick={() => store.mutate(store.edit.deleteRule(r.rule_id))}>Delete</button></li>)}</ul>}
    <div className="space-y-3 rounded border border-border p-3">
      <h3 className="font-semibold">Evaluate on the server</h3>
      <p className="text-sm text-muted">To evaluate, the server receives your <strong>listing identifiers and rule parameters</strong>. It never receives notes, thesis text, watchlist names or tags. Evaluation compares only published generations; it does not scan or fetch anything.</p>
      <button type="button" className={btn} disabled={busy || !online || access !== "READY" || Object.keys(state.rules).length === 0} onClick={() => void evaluate()}>{busy ? "Evaluating…" : "Evaluate now"}</button>
      {!online && <Status>Offline: evaluation is unavailable. Your rules are saved locally.</Status>}
      {online && access !== "READY" && <Status>{accessText(access)} Rules cannot be evaluated yet; they stay saved in this browser.</Status>}
      {problem && <Status alert>{problem}</Status>}
      {result && <Status>{result.state === "NO_RULES" ? "The server holds no rules." : `Evaluated: ${result.created.length} new alert${result.created.length === 1 ? "" : "s"}, ${result.unchanged} unchanged observation${result.unchanged === 1 ? "" : "s"} (no new alert), ${result.retracted} retracted, ${result.superseded} superseded, ${result.corrected} corrected, ${result.suppressed} held back by a cooldown.`}
        {result.unknown.length > 0 && <> {result.unknown.length} item{result.unknown.length === 1 ? " was" : "s were"} not evaluable (missing, stale, incomparable or blocked evidence — never treated as a trigger): {[...new Set(result.unknown.map(u => words(u.reason)))].join("; ")}.</>}
        {result.context.startsWith("UNAVAILABLE") && <> Contextual sources are unavailable; technical rules were still evaluated.</>}</Status>}
    </div>
  </Section>;
}
