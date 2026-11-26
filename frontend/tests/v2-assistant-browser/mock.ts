import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";
/** A stateful stand-in for the assistant API that serves ONLY payloads captured from the real backend (build_assistant_fixtures.py) and the backend's own error bodies.
 *  It enforces the server's lifecycle (unknown session -> 404, deleted -> 404, bounded answers, retain=false deletes after the first answer) and records every request.
 *  Tests tamper with a deep clone only where they say so (invalid structure, stale data, hostile text). The live spec uses NO interception at all. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Any = any;
export interface Seen { method: string; path: string; body: Any }
export type Failure = string | { status: number; body?: Any; raw?: string; contentType?: string };
export interface Opts {
  caps?: string; capsFail?: Failure; universe?: "ok" | "off" | "bad";
  scenario?: (req: Any) => string;
  mutateCaps?: (c: Any) => Any; mutatePlan?: (p: Any) => Any; mutateAnswer?: (a: Any) => Any; mutateCitation?: (c: Any) => Any;
  planFail?: Failure[]; answerFail?: Failure[]; usageFail?: Failure[]; citationFail?: Failure[]; deleteFail?: Failure[];
  usage?: string;
}
export const fixtures = (): Any => JSON.parse(readFileSync(process.env.TR_P19_BROWSER_FIXTURE!, "utf8"));
export const clone = (v: unknown): Any => JSON.parse(JSON.stringify(v));
export function defaultScenario(b: Any): string {
  if (b.mode === "DISCOVER") return b.consent_flags.ai_processing ? "discover" : "discover_noai";
  if (b.mode === "INVESTIGATE") return b.consent_flags.retain_session ? "investigate" : "retain_off";
  return b.mode === "EXPLAIN" ? "explain" : "monitor";
}
interface Hold { release: () => void; fail: (f: Failure) => void }
export function installBackend(page: Page, fx: Any, o: Opts = {}) {
  const seen: Seen[] = [];
  const sessions = new Map<string, { key: string; answers: number; deleted: boolean }>();
  const holds: Record<string, { gate: Promise<void>; fail?: Failure }[]> = {};
  const queues: Record<string, Failure[]> = { plan: [...(o.planFail ?? [])], answer: [...(o.answerFail ?? [])], usage: [...(o.usageFail ?? [])], citation: [...(o.citationFail ?? [])], delete: [...(o.deleteFail ?? [])] };
  let capsKey = o.caps ?? "capabilities", capsFail = o.capsFail;
  const hold = (kind: string): Hold => {
    let resolve!: () => void; const entry: { gate: Promise<void>; fail?: Failure } = { gate: new Promise<void>(r => { resolve = r; }) };
    (holds[kind] ??= []).push(entry);
    return { release: () => resolve(), fail: f => { entry.fail = f; resolve(); } };
  };
  const failure = (f: Failure) => (typeof f === "string" ? { status: fx[f].status, body: JSON.stringify(fx[f].body), type: "application/json" } : { status: f.status, body: f.raw ?? JSON.stringify(f.body ?? {}), type: f.contentType ?? "application/json" });
  const ready = (async () => {
    await page.route("**/api/v2/serving/leaderboard**", async route => {
      if (o.universe === "off") return route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ detail: { schema_version: "P05_V1", code: "SERVING_DISABLED" } }) });
      if (o.universe === "bad") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ hacked: true }) });
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fx.leaderboard) });
    });
    await page.route("**/api/v2/assistant/**", async route => {
      const req = route.request(), u = new URL(req.url()), path = u.pathname.replace("/api/v2/assistant", "");
      let body: Any = null; try { body = req.postDataJSON(); } catch { /* no body */ }
      seen.push({ method: req.method(), path, body });
      const send = (b: unknown, status = 200, type = "application/json") => route.fulfill({ status, contentType: type, body: typeof b === "string" ? b : JSON.stringify(b), headers: { "cache-control": "no-store" } });
      const kind = path === "/capabilities" ? "caps" : path === "/plan" ? "plan" : path === "/answer" ? "answer" : path === "/usage" ? "usage" : req.method() === "DELETE" ? "delete" : path.includes("/citations/") ? "citation" : "other";
      const h = holds[kind]?.shift(); if (h) await h.gate;
      const injected = h?.fail ?? (kind === "caps" ? capsFail : queues[kind]?.shift());
      if (injected) { const f = failure(injected); return send(f.body, f.status, f.type); }
      if (kind === "caps") return send(o.mutateCaps ? o.mutateCaps(clone(fx[capsKey])) : fx[capsKey]);
      if (kind === "plan") {
        const key = (o.scenario ?? defaultScenario)(body), plan = clone(fx[key + "_plan"]);
        if (!fx[key + "_plan"]) return send(fx.error_invalid.body, 422);
        sessions.set(plan.session_id, { key, answers: 0, deleted: false });
        return send(o.mutatePlan ? o.mutatePlan(plan) : plan);
      }
      if (kind === "answer") {
        const s = sessions.get(body?.session_id);
        if (!s || s.deleted) return send(fx.error_session_not_found.body, 404);
        if (s.answers >= 3) return send(fx.error_already_answered.body, 409);
        s.answers++;
        const ans = clone(fx[s.key + "_answer"]);
        if (!JSON.parse(JSON.stringify(fx[s.key + "_plan"])).retain_session) s.deleted = true;     // retain=false: the server deletes the plan after the first answer
        return send(o.mutateAnswer ? o.mutateAnswer(ans) : ans);
      }
      if (kind === "usage") return send(fx[o.usage ?? "usage"]);
      if (kind === "delete") {
        const sid = /\/sessions\/(ses_[0-9a-f]{32})/.exec(path)?.[1] ?? ""; const s = sessions.get(sid);
        if (!s) return send(fx.error_session_not_found.body, 404);
        s.deleted = true; return send(fx.delete_response);
      }
      if (kind === "citation") {
        const m = /\/sessions\/(ses_[0-9a-f]{32})\/citations\/(ev_[0-9a-f]{24})/.exec(path); const s = m && sessions.get(m[1]);
        if (!s || s.deleted) return send(fx.error_session_not_found.body, 404);
        if (m![2] === fx.citation_evidence_id && s.key === "investigate") return send(o.mutateCitation ? o.mutateCitation(clone(fx.citation)) : fx.citation);
        return send(fx.error_citation_unknown.body, 404);
      }
      return send(fx.error_invalid.body, 422);
    });
  })();
  return { seen, ready, hold, sessions, setCaps: (k: string, f?: Failure) => { capsKey = k; capsFail = f; },
    count: (method: string, path: string) => seen.filter(s => s.method === method && s.path === path).length };
}
export const lastBody = (seen: Seen[], path: string): Any => [...seen].reverse().find(s => s.path === path && s.method === "POST")?.body;
/** The capture script omits keys it does not set; the UI always sends the full request with explicit nulls/empties. Both mean exactly the same to the server (they are its defaults). */
export function normalize(req: Any): Any {
  const ctx = req.additional_context === undefined || req.additional_context === null ? null
    : { horizon: null, sectors: [], excluded_industries: [], source_priorities: [], risk_emphasis: null, securities: [], cutoff: null, notes: null, ...req.additional_context };
  return { selected_universe: null, as_of: null, ...req, additional_context: ctx };
}
