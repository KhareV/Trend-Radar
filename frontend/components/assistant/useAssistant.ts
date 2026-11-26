"use client";
/** All Ask TrendRadar server interaction and the state that depends on it. Nothing is persisted in the browser by any mechanism, and nothing outlives the page.
 *  Concurrency: every request holds a guard token (see lib/assistant/guard.ts). A result is applied ONLY if its token is still current; busy flags are derived from the guard, not from per-call booleans,
 *  so a late success / error / finally can neither overwrite nor unlock newer work. A denied (403) answer to ANY call scrubs claims, plan, usage and the active controls. */
import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "@/lib/assistant/api";
import type { AnswerResponse, Capabilities, PlanResponse, ResearchRequest, SourceRef, Usage } from "@/lib/assistant/contract";
import { createGuard, type Token } from "@/lib/assistant/guard";
import { checkAnswerAgainstPlan, checkPlanAgainstRequest, contractFailure, sameSource } from "@/lib/assistant/checks";
import { describeError, type UiError } from "@/lib/assistant/text";

export interface Slot<T> { phase: "idle" | "loading" | "ready" | "error"; data: T | null; error: UiError | null; stale: boolean }
const idle = <T,>(): Slot<T> => ({ phase: "idle", data: null, error: null, stale: false });
export type CapsStatus = "loading" | "ready" | "denied" | "offline" | "error";
export interface CitationCheck { phase: "loading" | "matches" | "changed" | "gone" | "error"; at: string | null; text: string }
export type PlanState = Slot<PlanResponse> & { request: null; spent: boolean };       // spent: the server will not answer this plan again
export type UniverseState = { phase: "loading" | "ready" | "unavailable"; entries: api.UniverseEntry[] };
export function useAssistant(onScopeChange?: () => void) {
  const [guard] = useState(createGuard);
  const [online, setOnline] = useState(true);
  const [capsStatus, setCapsStatus] = useState<CapsStatus>("loading");
  const [caps, setCaps] = useState<Slot<Capabilities>>(idle());
  const [plan, setPlan] = useState<PlanState>({ ...idle<PlanResponse>(), request: null, spent: false });
  const [answer, setAnswer] = useState<Slot<AnswerResponse>>(idle());
  const [usage, setUsage] = useState<Slot<Usage>>(idle());
  const [citations, setCitations] = useState<Record<string, CitationCheck>>({});
  const [universe, setUniverse] = useState<UniverseState>({ phase: "loading", entries: [] });
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState({ caps: false, plan: false, answer: false, usage: false, remove: false });
  const planRef = useRef<PlanState>(plan);
  const [citeKeys] = useState(() => new Set<string>());
  const cancelCitations = useCallback(() => { for (const k of citeKeys) guard.cancel(`cite:${k}`); citeKeys.clear(); }, [guard, citeKeys]);
  useEffect(() => { planRef.current = plan; }, [plan]);
  /** Busy flags are a snapshot of what the guard says is in flight RIGHT NOW (never a per-call boolean a late finish could clear). */
  const sync = useCallback(() => setBusy({ caps: guard.busy("caps"), plan: guard.busy("plan"), answer: guard.busy("answer"), usage: guard.busy("usage"), remove: guard.busy("delete") }), [guard]);
  const announce = useCallback((text: string) => setNotice(p => (p === text ? text + "​" : text)), []);

  /** Everything a denied server must not leave behind. */
  const scrub = useCallback((error: UiError) => {
    const scopeChanged = error.code === "WORKSPACE_REBOUND" || error.code === "CAPABILITY_SCOPE_CHANGED" || error.code === "STORE_TAMPERED";
    if (scopeChanged) onScopeChange?.();
    guard.invalidate();
    setCapsStatus(scopeChanged ? "error" : "denied"); setCaps({ phase: "error", data: null, error, stale: false });
    setPlan({ ...idle<PlanResponse>(), request: null, spent: false }); planRef.current = { ...idle<PlanResponse>(), request: null, spent: false };
    setAnswer(idle()); setUsage(idle()); setCitations({}); setUniverse({ phase: "unavailable", entries: [] });
    announce(error.text); sync();
  }, [guard, announce, sync, onScopeChange]);

  const reloadCaps = useCallback(async () => {
    guard.invalidate(); cancelCitations();
    setPlan(p => p.data ? { ...p, stale: true } : { ...idle<PlanResponse>(), request: null, spent: false });
    setAnswer(p => p.data ? { ...p, stale: true } : idle());
    setCitations({});
    const tok = guard.begin("caps"); sync();
    setCaps(p => ({ ...p, phase: "loading", error: null })); setCapsStatus(s => (s === "ready" ? s : "loading"));
    try {
      const data = await api.getCapabilities(tok.signal);
      if (!guard.isCurrent(tok)) return;
      setCaps({ phase: "ready", data, error: null, stale: false }); setCapsStatus("ready");
    } catch (e) {
      if (tok.signal.aborted) return;
      const err = describeError(e);
      if (err.denied) { scrub(err); return; }
      if (!guard.isCurrent(tok)) return;
      setCaps(p => ({ phase: "error", data: p.data, error: err, stale: true })); setCapsStatus(p => (p === "ready" ? "ready" : err.kind === "OFFLINE" || err.kind === "TIMEOUT" ? "offline" : "error"));
      setPlan(p => (p.data ? { ...p, stale: true } : p)); setAnswer(p => (p.data ? { ...p, stale: true } : p));
      announce(err.text);
    } finally { guard.end(tok); sync(); }
  }, [guard, cancelCitations, scrub, sync, announce]);

  const loadUniverse = useCallback(async () => {
    const tok = guard.begin("universe");
    try { const entries = await api.getUniverse(tok.signal); if (guard.isCurrent(tok)) setUniverse({ phase: "ready", entries }); }
    catch { if (guard.isCurrent(tok) && !tok.signal.aborted) setUniverse({ phase: "unavailable", entries: [] }); }
    finally { guard.end(tok); }
  }, [guard]);

  const refreshUsage = useCallback(async () => {
    const tok = guard.begin("usage"); sync();
    setUsage(p => ({ ...p, phase: "loading", error: null }));
    try { const data = await api.getUsage(tok.signal); if (guard.isCurrent(tok)) setUsage({ phase: "ready", data, error: null, stale: false }); }
    catch (e) {
      if (tok.signal.aborted) return;
      const err = describeError(e);
      if (err.denied) scrub(err); else if (guard.isCurrent(tok)) setUsage(p => ({ phase: "error", data: p.data, error: err, stale: true }));
    } finally { guard.end(tok); sync(); }
  }, [guard, scrub, sync]);

  useEffect(() => {
    const t = setTimeout(() => { setOnline(typeof navigator === "undefined" ? true : navigator.onLine); void reloadCaps(); void loadUniverse(); }, 0);
    const down = () => {
      guard.invalidate(); cancelCitations(); sync(); setOnline(false);
      setCapsStatus(s => s === "ready" ? s : "offline");
      setCaps(p => ({ ...p, stale: true }));
      setPlan(p => p.data ? { ...p, stale: true } : { ...idle<PlanResponse>(), request: null, spent: false });
      setAnswer(p => p.data ? { ...p, stale: true } : idle());
      setUsage(p => p.data ? { ...p, stale: true } : idle());
      setCitations({}); announce("You are offline. Pending requests were cancelled. Results on screen are stale and cannot be re-verified.");
    };
    const up = () => { setOnline(true); announce("Back online. Reloading the assistant's capabilities; earlier results stay marked stale."); void reloadCaps(); };
    window.addEventListener("offline", down); window.addEventListener("online", up);
    return () => { clearTimeout(t); window.removeEventListener("offline", down); window.removeEventListener("online", up); guard.invalidate(); };
  }, [guard, cancelCitations, sync, reloadCaps, loadUniverse, announce]);

  /** Best effort and unobserved: free the server-side plan of a plan the page is dropping. A failure only means the server's own TTL applies. */
  const dropRemote = useCallback((p: PlanState) => {
    if (!p.data || (p.spent && !p.data.retain_session)) return;
    const tok = guard.begin(`drop:${p.data.session_id}`);
    void api.deleteSession(p.data.session_id, tok.signal).catch(() => undefined).finally(() => { guard.end(tok); sync(); });
  }, [guard, sync]);

  /** Forget the plan, its answer and anything still running for them. Used on every edit that shapes the plan. */
  const discard = useCallback((why: string) => {
    const hadWork = !!planRef.current.data || planRef.current.phase === "loading" || guard.busy("answer");
    guard.cancel("plan"); guard.cancel("answer"); guard.cancel("delete");
    cancelCitations();
    dropRemote(planRef.current);
    const empty = { ...idle<PlanResponse>(), request: null, spent: false };
    planRef.current = empty; setPlan(empty); setAnswer(idle()); setCitations({}); sync();
    if (hadWork) announce(why);
  }, [guard, cancelCitations, dropRemote, sync, announce]);

  const buildPlan = useCallback(async (request: ResearchRequest): Promise<UiError | "OK" | null> => {
    const previous = planRef.current;
    guard.cancel("answer"); guard.cancel("delete"); cancelCitations();
    dropRemote(previous);
    const tok = guard.begin("plan"); sync();
    const loading = { ...idle<PlanResponse>(), phase: "loading" as const, request: null, spent: false };
    planRef.current = loading; setPlan(loading); setAnswer(idle()); setCitations({});
    try {
      const data = await api.createPlan(request, tok.signal);
      if (!guard.isCurrent(tok)) return null;
      checkPlanAgainstRequest(data, request);
      const next: PlanState = { phase: "ready", data, error: null, stale: false, request: null, spent: false };
      planRef.current = next; setPlan(next); announce("Plan ready. Review each step, then run it."); void refreshUsage();
      return "OK";
    } catch (e) {
      if (tok.signal.aborted) return null;
      const err = describeError(e instanceof api.AssistantApiError ? e : contractFailureOf(e));
      if (err.denied) { scrub(err); return err; }
      if (!guard.isCurrent(tok)) return null;
      const failed: PlanState = { phase: "error", data: null, error: err, stale: false, request: null, spent: false };
      planRef.current = failed; setPlan(failed); announce(err.text);
      return err;
    } finally { guard.end(tok); sync(); }
  }, [guard, cancelCitations, dropRemote, refreshUsage, scrub, sync, announce]);

  const runPlan = useCallback(async () => {
    const current = planRef.current;
    if (!current.data || current.spent || current.stale || current.phase !== "ready" || !online) return;
    const planned = current.data;
    cancelCitations();
    const tok = guard.begin("answer"); sync();
    setAnswer({ phase: "loading", data: null, error: null, stale: false }); setCitations({});
    try {
      const data = await api.runAnswer({ session_id: planned.session_id, plan_id: planned.plan_id }, tok.signal);
      if (!guard.isCurrent(tok) || planRef.current.data?.plan_id !== planned.plan_id) return;
      checkAnswerAgainstPlan(data, planned);
      setAnswer({ phase: "ready", data, error: null, stale: false });
      const spent = { ...planRef.current, spent: true }; planRef.current = spent; setPlan(spent);
      announce(`Answer ready: ${data.answer.claims.length} claim${data.answer.claims.length === 1 ? "" : "s"}, state ${data.state.replaceAll("_", " ").toLowerCase()}.`); void refreshUsage();
    } catch (e) {
      if (tok.signal.aborted) return;
      const err = describeError(e instanceof api.AssistantApiError ? e : contractFailureOf(e));
      if (err.denied) { scrub(err); return; }
      if (!guard.isCurrent(tok)) return;
      setAnswer({ phase: "error", data: null, error: err, stale: false });
      if (e instanceof api.AssistantApiError && e.code && ["ALREADY_ANSWERED", "SESSION_NOT_FOUND", "SESSION_EXPIRED", "PLAN_MISMATCH", "STORE_TAMPERED"].includes(e.code)) { const spent = { ...planRef.current, spent: true }; planRef.current = spent; setPlan(spent); }
      announce(err.text);
    } finally { guard.end(tok); sync(); }
  }, [guard, online, cancelCitations, refreshUsage, scrub, sync, announce]);

  const deletePlan = useCallback(async () => {
    const current = planRef.current;
    if (!current.data) return;
    const sid = current.data.session_id;
    guard.cancel("answer"); cancelCitations();
    const tok = guard.begin("delete"); sync();
    try {
      await api.deleteSession(sid, tok.signal);
      if (!guard.isCurrent(tok) || planRef.current.data?.session_id !== sid) return;
      const empty = { ...idle<PlanResponse>(), request: null, spent: false };
      planRef.current = empty; setPlan(empty); setAnswer(idle()); setCitations({});
      announce("The plan and its answer were removed from this page and the server. Spend and rate counters are not reset."); void refreshUsage();
    } catch (e) {
      if (tok.signal.aborted) return;
      const err = describeError(e);
      if (err.denied) scrub(err); else if (guard.isCurrent(tok)) announce(`The plan was NOT confirmed deleted: ${err.text}`);
    } finally { guard.end(tok); sync(); }
  }, [guard, cancelCitations, refreshUsage, scrub, sync, announce]);

  const recheck = useCallback(async (source: SourceRef) => {
    const planned = planRef.current.data;
    if (!planned) return;
    const key = `cite:${source.evidence_id}`, id = source.evidence_id;
    citeKeys.add(id);
    const tok: Token = guard.begin(key);
    setCitations(p => ({ ...p, [id]: { phase: "loading", at: null, text: "Re-checking this citation with a fresh rights check…" } }));
    try {
      const c = await api.getCitation(planned.session_id, id, tok.signal);
      if (!guard.isCurrent(tok) || planRef.current.data?.session_id !== planned.session_id) return;
      const ok = c.session_id === planned.session_id && sameSource(c.source_ref, source);
      if (!ok) {
        cancelCitations();
        setCitations({});
        const text = "The citation changed on the server. The answer and its passages were removed; build a new plan to retrieve current evidence.";
        setAnswer({ phase: "error", data: null, stale: false, error: { text, field: null, kind: "INVALID_RESPONSE", code: null, denied: false, clearSensitive: false } });
        setPlan(p => ({ ...p, stale: true })); announce(text); return;
      }
      const text = c.source_ref.quote === null
        ? "Re-checked: the server still returns this exact evidence record and vintage, and display is still allowed. No source passage is provided for this record."
        : "Re-checked: the server still returns this exact passage and vintage, and display is still allowed.";
      setCitations(p => ({ ...p, [id]: { phase: "matches", at: c.checked_at, text } }));
    } catch (e) {
      if (tok.signal.aborted) return;
      const err = describeError(e);
      if (err.denied) { scrub(err); return; }
      if (!guard.isCurrent(tok)) return;
      const gone = err.code === "CITATION_NOT_FOUND" || err.kind === "NOT_FOUND" || err.kind === "EXPIRED";
      // An unsuccessful fresh check cannot renew the old answer's authority.
      // This includes unavailable stores, rate/server errors and malformed 200s:
      // none proves that the previously displayed passage is still authorized.
      cancelCitations(); setCitations({});
      const text = gone
        ? "This citation is no longer available or no longer authorized. The answer and its passages were removed; build a new plan."
        : `The citation could not be validated. The answer and its passages were removed; build a new plan. ${err.text}`;
      setAnswer({ phase: "error", data: null, stale: false, error: { ...err, text } });
      setPlan(p => ({ ...p, stale: true })); announce(text);
    } finally { guard.end(tok); sync(); }
  }, [guard, citeKeys, cancelCitations, scrub, sync, announce]);

  return { online, capsStatus, caps, plan, answer, usage, citations, universe, notice, announce,
    busy,
    reloadCaps, buildPlan, runPlan, deletePlan, discard, refreshUsage, recheck, scrub };
}
function contractFailureOf(_e: unknown): api.AssistantApiError { void _e; return contractFailure(); }
