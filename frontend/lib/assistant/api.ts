/** The ONLY network boundary of Ask TrendRadar. Fixed paths, validated opaque ids, JSON bodies built from a validated request, no credentials / cookies / headers beyond Content-Type, no browser storage.
 *  Every call is `cache: "no-store"`, abortable, time-limited and parsed against the strict contract; anything that does not parse becomes INVALID_RESPONSE and is never rendered. */
import { BASE, RE, obj, parseAnswer, parseCapabilities, parseCitation, parseDelete, parseErrorCode, parsePlan, parseUsage, pat, str, type AnswerResponse, type Capabilities, type Citation, type ErrorCode, type PlanResponse, type ResearchRequest, type Usage } from "./contract";

export type FailureKind = "OFFLINE" | "TIMEOUT" | "DENIED" | "REJECTED" | "NOT_FOUND" | "CONFLICT" | "EXPIRED" | "BUSY" | "UNAVAILABLE" | "SERVER" | "INVALID_RESPONSE";
export class AssistantApiError extends Error {
  constructor(public kind: FailureKind, public code: ErrorCode | null = null, public status: number | null = null, public retryAfter: number | null = null) { super(kind); }
}
const MAX_BYTES = 2_000_000;

function kindOf(status: number): FailureKind {
  if (status === 403) return "DENIED";
  if (status === 404) return "NOT_FOUND";
  if (status === 409) return "CONFLICT";
  if (status === 410) return "EXPIRED";
  if (status === 429) return "BUSY";
  if (status === 503) return "UNAVAILABLE";
  if (status >= 400 && status < 500) return "REJECTED";
  return "SERVER";
}
async function send(method: "GET" | "POST" | "DELETE", url: string, body: unknown, signal: AbortSignal | undefined, timeoutMs: number): Promise<unknown> {
  if (signal?.aborted) throw new DOMException("aborted", "AbortError");
  if (typeof navigator !== "undefined" && navigator.onLine === false) throw new AssistantApiError("OFFLINE");
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), timeoutMs);
  const abort = () => ctl.abort();
  signal?.addEventListener("abort", abort, { once: true });
  try {
    const r = await fetch(url, { method, cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer", signal: ctl.signal,
      headers: body === undefined ? { Accept: "application/json" } : { Accept: "application/json", "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
    const raw = await r.text();
    if (raw.length > MAX_BYTES) throw new AssistantApiError("INVALID_RESPONSE", null, r.status);
    let parsed: unknown = null;
    try { parsed = raw ? JSON.parse(raw) : null; } catch { parsed = null; }
    if (!r.ok) {
      const retry = Number(r.headers.get("retry-after"));
      throw new AssistantApiError(kindOf(r.status), parseErrorCode(parsed), r.status, Number.isInteger(retry) && retry > 0 && retry <= 3600 ? retry : null);
    }
    if (r.status !== 200 || !(r.headers.get("content-type") ?? "").toLowerCase().includes("application/json") || parsed === null) throw new AssistantApiError("INVALID_RESPONSE", null, r.status);
    return parsed;
  } catch (e) {
    if (e instanceof AssistantApiError) throw e;
    if (signal?.aborted) throw new DOMException("aborted", "AbortError");
    throw new AssistantApiError(ctl.signal.aborted ? "TIMEOUT" : "OFFLINE");
  } finally { clearTimeout(timer); signal?.removeEventListener("abort", abort); }
}
async function call<T>(parse: (v: unknown) => T, method: "GET" | "POST" | "DELETE", path: string, body?: unknown, signal?: AbortSignal, timeoutMs = 20_000): Promise<T> {
  const parsed = await send(method, BASE + path, body, signal, timeoutMs);
  try { return parse(parsed); } catch { throw new AssistantApiError("INVALID_RESPONSE", null, 200); }
}
const sessionPath = (sid: string, suffix = ""): string => { if (!RE.session.test(sid)) throw new AssistantApiError("REJECTED", "INVALID_REQUEST"); return `/sessions/${sid}${suffix}`; };

export const getCapabilities = (s?: AbortSignal): Promise<Capabilities> => call(parseCapabilities, "GET", "/capabilities", undefined, s);
// The trusted server permits 90s of work plus cleanup. Long requests must not
// expire earlier in the browser and turn a completed opt-out answer into a retry.
const LONG_REQUEST_TIMEOUT_MS = 120_000;
export const createPlan = (request: ResearchRequest, s?: AbortSignal): Promise<PlanResponse> => call(parsePlan, "POST", "/plan", request, s, LONG_REQUEST_TIMEOUT_MS);
/** Execution is by the two opaque server-issued ids only. There is nowhere to put a step, argument, permission, right or workspace key. */
export const runAnswer = async (ids: { session_id: string; plan_id: string }, s?: AbortSignal): Promise<AnswerResponse> => {
  if (!RE.session.test(ids.session_id) || !RE.plan.test(ids.plan_id)) throw new AssistantApiError("REJECTED", "INVALID_REQUEST");
  return call(parseAnswer, "POST", "/answer", { session_id: ids.session_id, plan_id: ids.plan_id }, s, LONG_REQUEST_TIMEOUT_MS);
};
export const getUsage = (s?: AbortSignal): Promise<Usage> => call(parseUsage, "GET", "/usage", undefined, s);
export const deleteSession = async (sid: string, s?: AbortSignal): Promise<boolean> => (await call(parseDelete, "DELETE", sessionPath(sid), undefined, s)).deleted;
export const getCitation = async (sid: string, evidenceId: string, s?: AbortSignal): Promise<Citation> => {
  if (!RE.evidence.test(evidenceId)) throw new AssistantApiError("REJECTED", "INVALID_REQUEST");
  return call(parseCitation, "GET", sessionPath(sid, `/citations/${evidenceId}`), undefined, s, LONG_REQUEST_TIMEOUT_MS);
};

// ---------------------------------------------------------------------------------------------------------------------------- optional fixture-universe helper
/** A best-effort SUGGESTION list for the security / sector pickers, read from the existing v2 serving fixture. It is not an assistant dependency: if it is disabled or unreachable the user simply types references.
 *  Only ticker / listing id / name / sector strings are read, each validated; nothing else from that response is used. */
export interface UniverseEntry { ticker: string; listing_id: string; name: string | null; sector: string | null }
export async function getUniverse(signal?: AbortSignal): Promise<UniverseEntry[]> {
  const parsed = await send("GET", "/api/v2/serving/leaderboard?limit=100", undefined, signal, 8_000).catch(e => { if (e instanceof DOMException) throw e; throw new AssistantApiError("UNAVAILABLE"); });
  try {
    const o = obj(parsed, ["schema_version", "scan_run_id", "universe_revision_id", "as_of_session_date", "published_at", "method_version", "provider_vintages", "manifest_sha256", "rights_mode", "source", "quality", "data"]);
    if (o.rights_mode !== "SYNTHETIC_ONLY") throw new Error("rights");
    const data = obj(o.data, ["items", "total_count", "limit", "next_cursor", "order"]);
    if (!Array.isArray(data.items) || data.items.length > 500) throw new Error("items");
    return data.items.slice(0, 100).map((x): UniverseEntry => {
      const i = obj(x, Object.keys((x ?? {}) as Record<string, unknown>));
      return { ticker: pat(i.ticker, RE.securityRef, 40), listing_id: pat(i.listing_id, /^[A-Za-z0-9][A-Za-z0-9&._:-]{0,127}$/, 128), name: typeof i.name === "string" ? str(i.name, 120) : null, sector: typeof i.sector === "string" && RE.label.test(i.sector) ? str(i.sector, 64) : null };
    });
  } catch { throw new AssistantApiError("INVALID_RESPONSE"); }
}
