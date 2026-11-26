/** P19 Ask TrendRadar: strict transport contract. Mirrors backend/app/ai/contracts.py (P19_V1) and docs/phase-reports/P19-evidence/frontend-contract.json.
 *  Every response is parsed against a CLOSED shape (unknown fields reject), enums are checked, instants must be UTC-aware, text is control/bidi-stripped and bounded.
 *  Server text is inert data: nothing here produces a link, markup, path or executable value from a response. A citation is only ever an evidence id that matches the
 *  server's own pattern AND appears in a claim of the same response. Anything that does not parse is DISCARDED, never rendered. */

export const SCHEMA = "P19_V1";
export const BASE = "/api/v2/assistant";

export const MODES = ["DISCOVER", "INVESTIGATE", "EXPLAIN", "MONITOR"] as const;
export type Mode = (typeof MODES)[number];
export const TOOLS = ["search_screen_ast", "get_stock_evidence", "get_issuer_financials", "get_event_evidence", "get_public_sources", "get_coverage", "get_relationships", "get_watchlist_alerts", "run_existing_research", "read_event_studies"] as const;
export type ToolId = (typeof TOOLS)[number];
export const BASE_TOOLS: readonly ToolId[] = TOOLS.slice(0, 6);
export const CLAIM_TYPES = ["VERIFIED_SOURCE", "UNVERIFIED_REPORT", "MODEL_INFERENCE", "QUANT_MEASUREMENT", "RESEARCH_HYPOTHESIS"] as const;
export type ClaimType = (typeof CLAIM_TYPES)[number];
export const EVIDENCE_KINDS = ["SOURCE_EXCERPT", "FACT", "EVENT_CLAIM", "QUANT_METRIC", "COVERAGE", "RELATIONSHIP", "MACRO_OBSERVATION", "ALERT", "RESEARCH_RESULT", "EVENT_STUDY_RESULT"] as const;
export const SIDES = ["SUPPORTING", "CONTRADICTING", "CONTEXT"] as const;
export type Side = (typeof SIDES)[number];
export const COVERAGE_STATES = ["AVAILABLE", "PARTIAL", "UNAVAILABLE", "NOT_CONNECTED", "RIGHTS_WITHHELD", "STALE", "ERROR", "DISABLED", "NOT_RUN"] as const;
export type CoverageState = (typeof COVERAGE_STATES)[number];
export const ERROR_CODES = ["ASSISTANT_DISABLED", "BAD_CONTENT_LENGTH", "LENGTH_REQUIRED", "BODY_TOO_LARGE", "JSON_REQUIRED", "INVALID_REQUEST", "SECRET_DETECTED", "PERSONAL_DATA_DETECTED", "INVALID_COMBINATION", "AS_OF_IN_FUTURE", "AS_OF_BEFORE_ANY_GENERATION",
  "NO_PUBLISHED_GENERATION", "MODE_UNAVAILABLE", "PREREQUISITES_NOT_ACCEPTED", "SESSION_NOT_FOUND", "SESSION_EXPIRED", "PLAN_MISMATCH", "ALREADY_ANSWERED", "CITATION_NOT_FOUND", "RATE_LIMITED", "CONCURRENCY_LIMITED", "SESSION_LIMIT", "STORE_UNAVAILABLE",
  "STORE_TAMPERED", "REQUEST_TIMEOUT", "WORKSPACE_REBOUND", "CAPABILITY_SCOPE_CHANGED", "ASSISTANT_INTERNAL_ERROR", "INVALID_RESPONSE_CONTRACT"] as const;
export type ErrorCode = (typeof ERROR_CODES)[number];
export const FALLBACKS = ["PROVIDER_RATE_LIMITED", "PROVIDER_ERROR", "PROVIDER_TIMEOUT", "INVALID_MODEL_OUTPUT", "BUDGET_EXHAUSTED", "NO_CONSENT", "NO_AI_MODE", "PROVIDER_DISABLED"] as const;
export type Fallback = (typeof FALLBACKS)[number];
export const SOURCE_PRIORITIES = ["CORPORATE_FILING", "OFFICIAL_MACRO", "LICENSED_NEWS", "EXCHANGE_DISCLOSURE"] as const;
export type SourcePriority = (typeof SOURCE_PRIORITIES)[number];
export const HORIZONS = ["SHORT", "MEDIUM", "LONG"] as const;
export type Horizon = (typeof HORIZONS)[number];
export const RISKS = ["LOW", "BALANCED", "HIGH"] as const;
export type Risk = (typeof RISKS)[number];

export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };

// ---------------------------------------------------------------------------------------------------------------------------- primitives
const CONTROL = /[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g;
/** Strip control, zero-width and bidi-override characters from untrusted text. Newlines and tabs are kept (they are rendered with pre-wrap, never as markup). */
export const clean = (s: string): string => s.replace(CONTROL, "");
type Obj = Record<string, unknown>;
export function obj(v: unknown, allowed: readonly string[]): Obj {
  if (v === null || typeof v !== "object" || Array.isArray(v)) throw new Error("object");
  const o = v as Obj;
  for (const k of Object.keys(o)) if (!allowed.includes(k)) throw new Error(`undeclared field ${k.slice(0, 40)}`);
  return o;
}
export function str(v: unknown, max = 400, min = 0): string {
  if (typeof v !== "string" || v.length > max || v.length < min) throw new Error("text");
  return clean(v);
}
export const nstr = (v: unknown, max = 400): string | null => (v === null || v === undefined ? null : str(v, max));
export function int(v: unknown, min = 0, max = Number.MAX_SAFE_INTEGER): number {
  if (typeof v !== "number" || !Number.isSafeInteger(v) || v < min || v > max) throw new Error("integer");
  return v;
}
export const nint = (v: unknown, min = 0, max = Number.MAX_SAFE_INTEGER): number | null => (v === null || v === undefined ? null : int(v, min, max));
export function bool(v: unknown): boolean { if (typeof v !== "boolean") throw new Error("boolean"); return v; }
export function lit<T extends string>(v: unknown, options: readonly T[]): T { if (typeof v !== "string" || !(options as readonly string[]).includes(v)) throw new Error(`enum ${String(v).slice(0, 30)}`); return v as T; }
export function arr<T>(v: unknown, max: number, f: (x: unknown, i: number) => T, min = 0): T[] { if (!Array.isArray(v) || v.length > max || v.length < min) throw new Error("list"); return v.map(f); }
export function pat(v: unknown, re: RegExp, max = 200): string { const s = str(v, max); if (!re.test(s)) throw new Error("pattern"); return s; }
const INSTANT = /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(\.\d{1,9})?(Z|[+-](\d\d):(\d\d))$/;
/** Timezone-AWARE instant only. A naive string, a date-only string or a numeric timestamp is a contract failure. */
export function inst(v: unknown): string {
  const s = str(v, 40);
  const m = INSTANT.exec(s);
  if (!m || !Number.isFinite(Date.parse(s))) throw new Error("instant");
  const [y, mo, d, h, mi, sec] = [+m[1], +m[2], +m[3], +m[4], +m[5], +m[6]];
  const date = new Date(Date.UTC(y, mo - 1, d));           // engines roll 30 February over to March: the calendar is checked explicitly
  if (date.getUTCFullYear() !== y || date.getUTCMonth() !== mo - 1 || date.getUTCDate() !== d || h > 23 || mi > 59 || sec > 59 || (m[9] !== undefined && (+m[9] > 23 || +m[10] > 59))) throw new Error("instant");
  return s;
}
export const ninst = (v: unknown): string | null => (v === null || v === undefined ? null : inst(v));
export function day(v: unknown): string {
  const s = str(v, 10);
  const m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(s);
  if (!m) throw new Error("date");
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  if (d.getUTCFullYear() !== +m[1] || d.getUTCMonth() !== +m[2] - 1 || d.getUTCDate() !== +m[3]) throw new Error("date");
  return s;
}
export const nday = (v: unknown): string | null => (v === null || v === undefined ? null : day(v));
export const ms = (iso: string): number => Date.parse(iso);

export const RE = {
  session: /^ses_[0-9a-f]{32}$/, plan: /^pln_[0-9a-f]{32}$/, evidence: /^ev_[0-9a-f]{24}$/, claim: /^clm_[0-9a-f]{16}$/, contradiction: /^ctr_[0-9a-f]{16}$/, usage: /^use_[0-9a-f]{24}$/, sha: /^[0-9a-f]{64}$/,
  step: /^s[1-9][0-9]?$/, experiment: /^exp_[0-9a-f]{24}$/, securityRef: /^[A-Za-z0-9][A-Za-z0-9&._:-]{0,39}$/, label: /^[A-Za-z0-9][A-Za-z0-9 &/,.()-]{0,63}$/, decimal: /^-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?$/,
} as const;

/** Bounded, control-stripped JSON for the typed screen rule (depth, breadth, node count and string length capped). */
export function json(v: unknown, depth = 8, budget = { n: 5000 }): Json {
  if (--budget.n < 0) throw new Error("budget");
  if (v === null || typeof v === "boolean") return v;
  if (typeof v === "number") { if (!Number.isFinite(v)) throw new Error("number"); return v; }
  if (typeof v === "string") return str(v, 400);
  if (depth <= 0) throw new Error("depth");
  if (Array.isArray(v)) { if (v.length > 100) throw new Error("breadth"); return v.map(x => json(x, depth - 1, budget)); }
  if (typeof v === "object") {
    const e = Object.entries(v as Obj);
    if (e.length > 40) throw new Error("breadth");
    return Object.fromEntries(e.map(([k, x]) => [str(k, 60), json(x, depth - 1, budget)]));
  }
  throw new Error("json");
}
const strList = (v: unknown, max: number, len: number): string[] => arr(v, max, x => str(x, len));
const record = (v: unknown, maxKeys: number, len: number): Record<string, string> => {
  const o = obj(v, Object.keys((v ?? {}) as Obj));
  const e = Object.entries(o);
  if (e.length > maxKeys) throw new Error("breadth");
  return Object.fromEntries(e.map(([k, x]) => [str(k, 60), str(x, len)]));
};

// ---------------------------------------------------------------------------------------------------------------------------- request (what the page may send)
export interface ResearchRequest {
  question: string;
  additional_context: { horizon: Horizon | null; sectors: string[]; excluded_industries: string[]; source_priorities: SourcePriority[]; risk_emphasis: Risk | null; securities: string[]; cutoff: string | null; notes: string | null } | null;
  mode: Mode;
  selected_universe: string[] | null;
  as_of: string | null;
  consent_flags: { ai_processing: boolean; workspace_alerts: boolean; retain_session: boolean };
}

// ---------------------------------------------------------------------------------------------------------------------------- capabilities
export interface ToolPolicy { tool_id: ToolId; read_only: true; required_phase: string; optional: boolean; rights_scope: string[]; tenant_scope: "GLOBAL_SYNTHETIC_FIXTURE" | "SERVER_BOUND_FIXTURE_WORKSPACE"; budget: { max_calls_per_request: number; max_results: number; timeout_ms: number } }
export interface ToolStatus { policy: ToolPolicy; available: boolean; state: "AVAILABLE" | "PHASE_NOT_ACCEPTED" | "CAPABILITY_DISABLED" | "STORE_UNAVAILABLE" | "FIXTURE_WORKSPACE_UNCONFIGURED" }
export interface ModeStatus { mode: Mode; available: boolean; reason_code: string | null }
export interface Limits { budget_version: string; max_question_chars: number; max_context_notes_chars: number; max_body_bytes: number; max_tool_calls: number; max_plan_steps: number; max_claims: number; max_input_tokens: number; max_output_tokens: number;
  session_ttl_seconds: number; max_sessions: number; requests_per_minute: number; max_in_flight: number; daily_spend_cap_micros: number; monthly_spend_cap_micros: number; provider_timeout_ms: number; automatic_retries: number; spend_unit: "SYNTHETIC_MICRO_UNITS" }
export interface Capabilities {
  ai_mode: "MOCK" | "NO_AI";
  provider: { provider_id: string; locality: "NONE" | "LOCAL_DETERMINISTIC"; model_version: string | null; external_adapters: Record<string, string>; external_activation: { required_for_future_activation: string[] }; requested_provider_ignored: boolean };
  modes: ModeStatus[]; tools: ToolStatus[]; limits: Limits; versions: Record<string, string>; privacy: Record<string, string[]>; disclosures: string[];
}
const TOOL_STATES = ["AVAILABLE", "PHASE_NOT_ACCEPTED", "CAPABILITY_DISABLED", "STORE_UNAVAILABLE", "FIXTURE_WORKSPACE_UNCONFIGURED"] as const;
const LIMIT_KEYS = ["budget_version", "max_question_chars", "max_context_notes_chars", "max_body_bytes", "max_tool_calls", "max_plan_steps", "max_claims", "max_input_tokens", "max_output_tokens", "session_ttl_seconds", "max_sessions", "requests_per_minute", "max_in_flight",
  "daily_spend_cap_micros", "monthly_spend_cap_micros", "provider_timeout_ms", "automatic_retries", "spend_unit"] as const;
function parseToolStatus(x: unknown): ToolStatus {
  const o = obj(x, ["policy", "available", "state"]);
  const p = obj(o.policy, ["tool_id", "read_only", "required_phase", "optional", "rights_scope", "tenant_scope", "budget"]);
  const b = obj(p.budget, ["max_calls_per_request", "max_results", "timeout_ms"]);
  if (p.read_only !== true) throw new Error("a tool is read-only");
  const available = bool(o.available), state = lit(o.state, TOOL_STATES);
  if (available !== (state === "AVAILABLE")) throw new Error("tool availability");
  const tool_id = lit(p.tool_id, TOOLS);
  return { policy: { tool_id, read_only: true, required_phase: str(p.required_phase, 20), optional: bool(p.optional), rights_scope: strList(p.rights_scope, 12, 60), tenant_scope: lit(p.tenant_scope, ["GLOBAL_SYNTHETIC_FIXTURE", "SERVER_BOUND_FIXTURE_WORKSPACE"] as const),
    budget: { max_calls_per_request: int(b.max_calls_per_request, 1), max_results: int(b.max_results, 1), timeout_ms: int(b.timeout_ms, 100) } }, available, state };
}
export function parseCapabilities(v: unknown): Capabilities {
  const o = obj(v, ["schema_version", "state", "rights_mode", "ai_mode", "provider", "modes", "tools", "limits", "versions", "authentication", "privacy", "disclosures"]);
  if (o.schema_version !== SCHEMA || o.state !== "ENABLED_FIXTURE" || o.rights_mode !== "SYNTHETIC_ONLY") throw new Error("capability envelope");
  if (o.authentication !== "NOT_PRODUCTION_AUTHENTICATION_SINGLE_USER_DISPOSABLE_FIXTURE") throw new Error("authentication label");
  const ai_mode = lit(o.ai_mode, ["MOCK", "NO_AI"] as const);
  const pr = obj(o.provider, ["provider_id", "locality", "model_version", "external_adapters", "external_activation", "requested_provider_ignored"]);
  const act = obj(pr.external_activation, ["state", "reason_code", "required_for_future_activation", "bypassable_by_environment_or_client"]);
  if (act.state !== "BLOCKED" || act.bypassable_by_environment_or_client !== false) throw new Error("external providers must be closed");
  const adapters = record(pr.external_adapters, 20, 40);
  if (Object.values(adapters).some(x => x !== "DISABLED_UNCONFIGURED")) throw new Error("external adapter active");
  const modes = arr(o.modes, 4, x => { const m = obj(x, ["mode", "available", "reason_code"]); return { mode: lit(m.mode, MODES), available: bool(m.available), reason_code: nstr(m.reason_code, 64) }; }, 4);
  if (new Set(modes.map(m => m.mode)).size !== 4) throw new Error("modes");
  const tools = arr(o.tools, 10, parseToolStatus, 10);
  if (new Set(tools.map(t => t.policy.tool_id)).size !== 10) throw new Error("tools");
  const l = obj(o.limits, LIMIT_KEYS);
  const limits = { budget_version: str(l.budget_version, 40), spend_unit: lit(l.spend_unit, ["SYNTHETIC_MICRO_UNITS"] as const), ...Object.fromEntries(LIMIT_KEYS.filter(k => k !== "budget_version" && k !== "spend_unit").map(k => [k, int(l[k])])) } as unknown as Limits;
  const privacyRaw = obj(o.privacy, Object.keys((o.privacy ?? {}) as Obj));
  const privacy = Object.fromEntries(Object.entries(privacyRaw).slice(0, 20).map(([k, x]) => [str(k, 60), strList(x, 20, 300)]));
  return { ai_mode, provider: { provider_id: str(pr.provider_id, 60), locality: lit(pr.locality, ["NONE", "LOCAL_DETERMINISTIC"] as const), model_version: nstr(pr.model_version, 80), external_adapters: adapters,
    external_activation: { required_for_future_activation: strList(act.required_for_future_activation, 20, 300) }, requested_provider_ignored: bool(pr.requested_provider_ignored) },
    modes, tools, limits, versions: record(o.versions, 20, 80), privacy, disclosures: strList(o.disclosures, 20, 400) };
}

// ---------------------------------------------------------------------------------------------------------------------------- plan
export interface Eligibility { state: "ELIGIBLE" | "UNAVAILABLE"; reason_code: string | null }
export interface PlanStep { step_id: string; tool: ToolId; reason: string; eligibility: Eligibility; right_requirements: { operation: string; asset_field: string; applies: string }[]; limits: { max_results: number; timeout_ms: number }; args: Record<string, Json> }
export interface Identity { reference: string; state: "RESOLVED" | "UNRESOLVED" | "IDENTITY_UNRESOLVED"; listing_id: string | null; issuer_id: string | null; instrument_id: string | null }
export interface Pins { state: "PINNED" | "UNAVAILABLE"; scan_run_id: string | null; manifest_sha256: string | null; published_at: string | null; as_of_session_date: string | null; method_version: string | null; context_cutoff: string }
export interface Plan { plan_version: string; preferences: { horizon: Horizon | null; risk_emphasis: Risk | null; source_priorities: SourcePriority[] }; mode: Mode; intent: string; steps: PlanStep[]; available_capabilities: { tool_id: ToolId; available: boolean; reason_code: string | null }[]; assumptions: string[]; identities: Identity[]; unresolved_references: string[]; max_tool_calls: number }
export interface PlanResponse { session_id: string; plan_id: string; plan_hash: string; created_at: string; expires_at: string; retain_session: boolean; ai_mode: "MOCK" | "NO_AI"; ai_consented: boolean; plan: Plan; pins: Pins; notes_received: boolean; versions: Record<string, string>; disclosures: string[] }

const sha = (v: unknown): string => pat(v, RE.sha, 64);
const runId = (v: unknown): string => str(v, 128, 1);
const STEP_ARGS: Record<ToolId, readonly string[]> = {
  search_screen_ast: ["scan_run_id", "manifest_sha256", "screen", "max_results"], get_stock_evidence: ["scan_run_id", "manifest_sha256", "listing_ids", "from_step", "from_limit"],
  get_issuer_financials: ["scan_run_id", "manifest_sha256", "listing_id", "issuer_id", "as_known_at", "consolidation"], get_event_evidence: ["scan_run_id", "manifest_sha256", "listing_id", "issuer_id", "as_known_at", "consolidation"],
  get_public_sources: ["issuer_id", "as_of", "source_priorities", "max_documents"], get_coverage: ["scan_run_id", "manifest_sha256", "as_of"],
  get_relationships: ["entity_id", "as_known_at", "scan_run_id", "manifest_sha256", "max_hops", "max_nodes"], get_watchlist_alerts: ["status", "limit", "as_of"],
  run_existing_research: ["experiment_id", "as_known_at"], read_event_studies: ["experiment_id", "as_known_at"],
};
/** Typed per-tool argument check. There is NO field through which a step could carry SQL, a URL, a path, a permission, a credential or a workspace key. */
function parseArgs(tool: ToolId, v: unknown): Record<string, Json> {
  const a = obj(v, STEP_ARGS[tool]);
  const out: Record<string, Json> = {};
  const set = (k: string, val: Json) => { out[k] = val; };
  for (const k of Object.keys(a)) {
    const x = a[k];
    if (k === "scan_run_id") set(k, runId(x));
    else if (k === "manifest_sha256") set(k, sha(x));
    else if (k === "screen") { const s = json(x); if (s === null || typeof s !== "object" || Array.isArray(s)) throw new Error("screen"); set(k, s); }
    else if (k === "as_known_at" || k === "as_of") set(k, inst(x));
    else if (k === "listing_ids") set(k, x === null ? null : arr(x, 5, y => pat(y, /^[A-Za-z0-9][A-Za-z0-9&._:-]{0,127}$/, 128)));
    else if (k === "listing_id") set(k, pat(x, /^[A-Za-z0-9][A-Za-z0-9&._:-]{0,127}$/, 128));
    else if (k === "issuer_id") set(k, pat(x, /^[A-Za-z0-9_.:-]{1,64}$/, 64));
    else if (k === "from_step") set(k, x === null ? null : pat(x, RE.step, 3));
    else if (k === "experiment_id") set(k, pat(x, RE.experiment, 28));
    else if (k === "entity_id") set(k, pat(x, /^(macro|sector|issuer):[A-Za-z0-9_.:-]+$/, 140));
    else if (k === "consolidation") set(k, lit(x, ["CONSOLIDATED", "STANDALONE"] as const));
    else if (k === "status") set(k, x === null ? null : lit(x, ["ACTIVE", "ACKNOWLEDGED", "DISMISSED", "RETRACTED", "SUPERSEDED"] as const));
    else if (k === "source_priorities") set(k, arr(x, 4, y => lit(y, SOURCE_PRIORITIES)));
    else set(k, int(x, 1, 100));      // max_results, from_limit, max_documents, max_hops, max_nodes, limit
  }
  return out;
}
function parsePreferences(v: unknown): Plan["preferences"] {
  if (v === undefined) return { horizon: null, risk_emphasis: null, source_priorities: [] };
  const o = obj(v, ["horizon", "risk_emphasis", "source_priorities"]);
  return { horizon: o.horizon === null ? null : lit(o.horizon, HORIZONS), risk_emphasis: o.risk_emphasis === null ? null : lit(o.risk_emphasis, RISKS), source_priorities: arr(o.source_priorities, 4, x => lit(x, SOURCE_PRIORITIES)) };
}
export function parsePlan(v: unknown): PlanResponse {
  const o = obj(v, ["schema_version", "session_id", "plan_id", "plan_hash", "created_at", "expires_at", "retain_session", "ai_mode", "ai_consented", "plan", "pins", "notes_received", "versions", "disclosures"]);
  if (o.schema_version !== SCHEMA) throw new Error("schema");
  const p = obj(o.plan, ["plan_version", "preferences", "mode", "intent", "steps", "available_capabilities", "assumptions", "identities", "unresolved_references", "max_tool_calls"]);
  const pn = obj(o.pins, ["state", "scan_run_id", "manifest_sha256", "published_at", "as_of_session_date", "method_version", "context_cutoff"]);
  const pins: Pins = { state: lit(pn.state, ["PINNED", "UNAVAILABLE"] as const), scan_run_id: pn.scan_run_id === null ? null : runId(pn.scan_run_id), manifest_sha256: pn.manifest_sha256 === null ? null : sha(pn.manifest_sha256), published_at: ninst(pn.published_at),
    as_of_session_date: nday(pn.as_of_session_date), method_version: nstr(pn.method_version, 60), context_cutoff: inst(pn.context_cutoff) };
  if (pins.state === "PINNED" && (!pins.scan_run_id || !pins.manifest_sha256)) throw new Error("a pinned plan names its generation");
  const caps = arr(p.available_capabilities, 10, x => { const c = obj(x, ["tool_id", "available", "reason_code"]); return { tool_id: lit(c.tool_id, TOOLS), available: bool(c.available), reason_code: nstr(c.reason_code, 64) }; });
  const steps = arr(p.steps, 12, (x): PlanStep => {
    const s = obj(x, ["step_id", "tool", "reason", "eligibility", "right_requirements", "limits", "args"]);
    const tool = lit(s.tool, TOOLS), el = obj(s.eligibility, ["state", "reason_code"]), lim = obj(s.limits, ["max_results", "timeout_ms"]);
    const eligibility: Eligibility = { state: lit(el.state, ["ELIGIBLE", "UNAVAILABLE"] as const), reason_code: nstr(el.reason_code, 64) };
    if (eligibility.state === "ELIGIBLE" && eligibility.reason_code !== null) throw new Error("eligible step with a reason");
    const cap = caps.find(c => c.tool_id === tool);
    if (eligibility.state === "ELIGIBLE" && cap && !cap.available) throw new Error("an unavailable capability cannot be eligible");
    const args = parseArgs(tool, s.args);
    if (eligibility.state === "ELIGIBLE") {
      if (pins.state !== "PINNED" && "scan_run_id" in args) throw new Error("an eligible generation step needs a pinned generation");
      if (pins.state === "PINNED" && "scan_run_id" in args && (args.scan_run_id !== pins.scan_run_id || args.manifest_sha256 !== pins.manifest_sha256)) throw new Error("step does not use the pinned generation");
    }
    return { step_id: pat(s.step_id, RE.step, 3), tool, reason: str(s.reason, 300, 1), eligibility, args,
      right_requirements: arr(s.right_requirements, 8, r => { const q = obj(r, ["operation", "asset_field", "applies"]); return { operation: lit(q.operation, ["retain", "display", "internal_calculation", "derived_data", "historical_research", "third_party_ai"] as const), asset_field: str(q.asset_field, 32), applies: lit(q.applies, ["EACH_USE"] as const) }; }),
      limits: { max_results: int(lim.max_results, 1, 100), timeout_ms: int(lim.timeout_ms, 100, 10000) } };
  });
  if (new Set(steps.map(s => s.step_id)).size !== steps.length) throw new Error("duplicate step ids");
  const max = int(p.max_tool_calls, 1, 20);
  if (steps.length > max) throw new Error("more steps than the tool-call cap");
  const created = inst(o.created_at), expires = inst(o.expires_at);
  if (ms(expires) <= ms(created)) throw new Error("expiry");
  return { session_id: pat(o.session_id, RE.session, 40), plan_id: pat(o.plan_id, RE.plan, 40), plan_hash: sha(o.plan_hash), created_at: created, expires_at: expires, retain_session: bool(o.retain_session), ai_mode: lit(o.ai_mode, ["MOCK", "NO_AI"] as const),
    ai_consented: bool(o.ai_consented), notes_received: bool(o.notes_received), versions: record(o.versions, 20, 80), disclosures: strList(o.disclosures, 20, 400), pins,
    plan: { plan_version: lit(p.plan_version, ["P19_PLANNER_RULES_V1"] as const), preferences: parsePreferences(p.preferences), mode: lit(p.mode, MODES), intent: lit(p.intent, ["SCREEN_AND_EXAMINE", "EXAMINE_SECURITY", "EXPLAIN_SECURITY", "REVIEW_ALERTS"] as const), steps, available_capabilities: caps,
      assumptions: strList(p.assumptions, 20, 400), max_tool_calls: max, unresolved_references: strList(p.unresolved_references, 10, 60),
      identities: arr(p.identities, 30, (x): Identity => { const i = obj(x, ["reference", "state", "listing_id", "issuer_id", "instrument_id"]); return { reference: str(i.reference, 40), state: lit(i.state, ["RESOLVED", "UNRESOLVED", "IDENTITY_UNRESOLVED"] as const), listing_id: nstr(i.listing_id, 128), issuer_id: nstr(i.issuer_id, 64), instrument_id: nstr(i.instrument_id, 128) }; }) } };
}

// ---------------------------------------------------------------------------------------------------------------------------- answer
export interface SourceRef { evidence_id: string; tool: ToolId; kind: (typeof EVIDENCE_KINDS)[number]; record_id: string | null; source_id: string | null; document_id: string | null; document_revision: number | null; document_hash: string | null;
  span: { start: number; end: number; digest: string } | null; scan_run_id: string | null; manifest_sha256: string | null; quote: string | null; quote_flags: string[]; published_at: string | null; available_at: string | null }
export interface Vintage { kind: "DOCUMENT" | "GENERATION" | "REGISTRY" | "RESULT"; ref_id: string; revision: number | null; content_hash: string | null; published_at: string | null; available_at: string | null; method_version: string | null }
export interface Rights { display: "ALLOWED"; basis: "SYNTHETIC_FIXTURE_ONLY"; checked_at: string; processing: "LOCAL_DETERMINISTIC" | "LOCAL_SIMULATED" }
export interface Claim { claim_id: string; claim_type: ClaimType; side: Side; text: string; source_refs: SourceRef[]; known_at: string; document_vintage: Vintage[]; identity: { issuer_id: string | null; instrument_id: string | null; listing_id: string | null };
  scope: { kind: string; consolidation: string | null; basis: string | null; note: string | null };
  numeric: { value: string; unit: string; period_start: string | null; period_end: string | null; period_type: string | null; as_of_session_date: string | null } | null; limitations: string[]; rights: Rights; template_id: string | null }
export interface CoverageEntry { tool: ToolId; step_id: string; state: CoverageState; reason_code: string | null; visible: number; withheld: number; truncated: boolean; stale: boolean }
export interface Contradiction { contradiction_id: string; basis: string; claim_ids: string[]; description: string; evidence_ids: string[] }
export interface AiStatus { mode: "MOCK" | "NO_AI"; consented: boolean; fallback: Fallback | null; provider_id: string; model_version: string | null }
export interface AnswerResponse { session_id: string; plan_id: string; plan_hash: string; state: "ANSWERED" | "PARTIAL" | "WITHHELD" | "NO_EVIDENCE"; generated_at: string; context_cutoff: string; pins: Pins; ai: AiStatus;
  answer: { claims: Claim[]; coverage: CoverageEntry[]; contradictions: Contradiction[]; model_version: string | null }; unavailable: { tool: ToolId | null; step_id: string | null; reason_code: string; message: string }[]; disclosures: string[]; usage_id: string;
  versions: Record<string, string>; cited_evidence: number; final_authorization: "PASSED" | "REDUCED" | "WITHHELD" }

function parsePins(v: unknown): Pins {
  const pn = obj(v, ["state", "scan_run_id", "manifest_sha256", "published_at", "as_of_session_date", "method_version", "context_cutoff"]);
  return { state: lit(pn.state, ["PINNED", "UNAVAILABLE"] as const), scan_run_id: pn.scan_run_id === null ? null : runId(pn.scan_run_id), manifest_sha256: pn.manifest_sha256 === null ? null : sha(pn.manifest_sha256), published_at: ninst(pn.published_at),
    as_of_session_date: nday(pn.as_of_session_date), method_version: nstr(pn.method_version, 60), context_cutoff: inst(pn.context_cutoff) };
}
export function parseSourceRef(x: unknown): SourceRef {
  const r = obj(x, ["evidence_id", "tool", "kind", "record_id", "source_id", "document_id", "document_revision", "document_hash", "span", "scan_run_id", "manifest_sha256", "quote", "quote_flags", "published_at", "available_at"]);
  const span = r.span === null || r.span === undefined ? null : (() => { const s = obj(r.span, ["start", "end", "digest"]); const start = int(s.start), end = int(s.end); if (end < start) throw new Error("span"); return { start, end, digest: str(s.digest, 128) }; })();
  return { evidence_id: pat(r.evidence_id, RE.evidence, 40), tool: lit(r.tool, TOOLS), kind: lit(r.kind, EVIDENCE_KINDS), record_id: nstr(r.record_id, 160), source_id: nstr(r.source_id, 128), document_id: nstr(r.document_id, 160), document_revision: nint(r.document_revision),
    document_hash: nstr(r.document_hash, 64), span, scan_run_id: nstr(r.scan_run_id, 128), manifest_sha256: r.manifest_sha256 === null || r.manifest_sha256 === undefined ? null : sha(r.manifest_sha256), quote: nstr(r.quote, 700), quote_flags: strList(r.quote_flags ?? [], 8, 60),
    published_at: ninst(r.published_at), available_at: ninst(r.available_at) };
}
function parseRights(x: unknown): Rights {
  const r = obj(x, ["display", "basis", "checked_at", "processing"]);
  return { display: lit(r.display, ["ALLOWED"] as const), basis: lit(r.basis, ["SYNTHETIC_FIXTURE_ONLY"] as const), checked_at: inst(r.checked_at), processing: lit(r.processing, ["LOCAL_DETERMINISTIC", "LOCAL_SIMULATED"] as const) };
}
const FACT_TYPES: readonly ClaimType[] = ["VERIFIED_SOURCE", "UNVERIFIED_REPORT", "QUANT_MEASUREMENT"];
export function parseAnswer(v: unknown): AnswerResponse {
  const o = obj(v, ["schema_version", "session_id", "plan_id", "plan_hash", "state", "generated_at", "context_cutoff", "pins", "ai", "answer", "unavailable", "disclosures", "usage_id", "versions", "cited_evidence", "final_authorization"]);
  if (o.schema_version !== SCHEMA) throw new Error("schema");
  const a = obj(o.answer, ["claims", "coverage", "contradictions", "model_version"]);
  const aiRaw = obj(o.ai, ["mode", "consented", "fallback", "provider_id", "model_version"]);
  const ai: AiStatus = { mode: lit(aiRaw.mode, ["MOCK", "NO_AI"] as const), consented: bool(aiRaw.consented), fallback: aiRaw.fallback === null ? null : lit(aiRaw.fallback, FALLBACKS), provider_id: str(aiRaw.provider_id, 60), model_version: nstr(aiRaw.model_version, 80) };
  const pins = parsePins(o.pins), cutoff = inst(o.context_cutoff);
  if (pins.context_cutoff !== cutoff && ms(pins.context_cutoff) !== ms(cutoff)) throw new Error("cutoff differs from the pin");
  const interpretationAllowed = ai.mode === "MOCK" && ai.consented && ai.fallback === null;
  const seenEvidence = new Map<string, SourceRef>();
  const claims = arr(a.claims, 40, (x): Claim => {
    const c = obj(x, ["claim_id", "claim_type", "side", "text", "source_refs", "known_at", "document_vintage", "identity", "scope", "numeric", "limitations", "rights", "template_id"]);
    const claim_type = lit(c.claim_type, CLAIM_TYPES), known_at = inst(c.known_at);
    if (ms(known_at) > ms(cutoff)) throw new Error("a claim known after the evidence cutoff");
    const template_id = nstr(c.template_id, 60);
    const refs = arr(c.source_refs, 8, parseSourceRef, 1);
    for (const r of refs) {
      if (r.available_at && ms(r.available_at) > ms(cutoff)) throw new Error("evidence available after the cutoff");
      const prior = seenEvidence.get(r.evidence_id);
      if (prior && (prior.quote !== r.quote || prior.tool !== r.tool || prior.kind !== r.kind || prior.document_hash !== r.document_hash)) throw new Error("one evidence id with two bodies");
      seenEvidence.set(r.evidence_id, r);
    }
    const id = obj(c.identity, ["issuer_id", "instrument_id", "listing_id"]), sc = obj(c.scope, ["kind", "consolidation", "basis", "note"]);
    const existingSourceInterpretation = template_id === null && (
      (claim_type === "MODEL_INFERENCE" && refs.every(r => r.tool === "get_event_evidence" && r.kind === "EVENT_CLAIM" && r.document_id !== null && r.span !== null)) ||
      (claim_type === "RESEARCH_HYPOTHESIS" && sc.basis === "SECTOR_HYPOTHESIS" && refs.every(r => r.tool === "get_relationships" && r.kind === "RELATIONSHIP"))
    );
    if (!interpretationAllowed && !FACT_TYPES.includes(claim_type) && !existingSourceInterpretation) throw new Error("new interpretation without a consented, working model");
    const numeric = c.numeric === null || c.numeric === undefined ? null : (() => {
      const n = obj(c.numeric, ["value", "unit", "period_start", "period_end", "period_type", "as_of_session_date"]);
      if (!FACT_TYPES.includes(claim_type)) throw new Error("a number beside an interpretation");
      return { value: pat(n.value, RE.decimal, 40), unit: str(n.unit, 64, 1), period_start: nday(n.period_start), period_end: nday(n.period_end), period_type: nstr(n.period_type, 20), as_of_session_date: nday(n.as_of_session_date) };
    })();
    return { claim_id: pat(c.claim_id, RE.claim, 24), claim_type, side: lit(c.side, SIDES), text: str(c.text, 900, 1), source_refs: refs, known_at, numeric, limitations: strList(c.limitations, 10, 400), rights: parseRights(c.rights),
      template_id,
      document_vintage: arr(c.document_vintage, 8, (y): Vintage => { const t = obj(y, ["kind", "ref_id", "revision", "content_hash", "published_at", "available_at", "method_version"]);
        return { kind: lit(t.kind, ["DOCUMENT", "GENERATION", "REGISTRY", "RESULT"] as const), ref_id: str(t.ref_id, 160), revision: nint(t.revision), content_hash: nstr(t.content_hash, 64), published_at: ninst(t.published_at), available_at: ninst(t.available_at), method_version: nstr(t.method_version, 60) }; }),
      identity: { issuer_id: nstr(id.issuer_id, 64), instrument_id: nstr(id.instrument_id, 128), listing_id: nstr(id.listing_id, 128) },
      scope: { kind: lit(sc.kind, ["LISTING", "ISSUER", "UNIVERSE", "SECTOR", "MACRO", "WORKSPACE_FIXTURE", "STUDY", "COVERAGE"] as const), consolidation: nstr(sc.consolidation, 40), basis: nstr(sc.basis, 60), note: nstr(sc.note, 200) } };
  });
  const claimIds = new Set(claims.map(c => c.claim_id));
  if (claimIds.size !== claims.length) throw new Error("duplicate claim ids");
  const contradictions = arr(a.contradictions, 20, (x): Contradiction => {
    const c = obj(x, ["contradiction_id", "basis", "claim_ids", "description", "evidence_ids"]);
    const ids = arr(c.claim_ids, 6, y => pat(y, RE.claim, 24), 1), ev = arr(c.evidence_ids, 8, y => pat(y, RE.evidence, 40), 1);
    if (ids.some(i => !claimIds.has(i)) || ev.some(e => !seenEvidence.has(e))) throw new Error("contradiction cites an item that is not in the answer");
    return { contradiction_id: pat(c.contradiction_id, RE.contradiction, 24), basis: lit(c.basis, ["CONTESTED_CLAIM", "COUNTER_EVIDENCE", "NOT_MET_CRITERION", "SOURCE_DISAGREEMENT", "SUPERSEDED_OR_WITHDRAWN"] as const), claim_ids: ids, description: str(c.description, 400), evidence_ids: ev };
  });
  const state = lit(o.state, ["ANSWERED", "PARTIAL", "WITHHELD", "NO_EVIDENCE"] as const), auth = lit(o.final_authorization, ["PASSED", "REDUCED", "WITHHELD"] as const);
  if ((state === "WITHHELD" || state === "NO_EVIDENCE" || auth === "WITHHELD") && claims.length) throw new Error("a withheld answer carries no claims");
  if ((state === "ANSWERED" || state === "PARTIAL") && !claims.length) throw new Error("an answer without claims");
  const coverage = arr(a.coverage, 30, (x): CoverageEntry => { const e = obj(x, ["tool", "step_id", "state", "reason_code", "visible", "withheld", "truncated", "stale"]);
    return { tool: lit(e.tool, TOOLS), step_id: pat(e.step_id, RE.step, 3), state: lit(e.state, COVERAGE_STATES), reason_code: nstr(e.reason_code, 64), visible: int(e.visible), withheld: int(e.withheld), truncated: e.truncated === undefined ? false : bool(e.truncated), stale: e.stale === undefined ? false : bool(e.stale) }; });
  return { session_id: pat(o.session_id, RE.session, 40), plan_id: pat(o.plan_id, RE.plan, 40), plan_hash: sha(o.plan_hash), state, generated_at: inst(o.generated_at), context_cutoff: cutoff, pins, ai, usage_id: pat(o.usage_id, RE.usage, 40),
    answer: { claims, coverage, contradictions, model_version: nstr(a.model_version, 80) }, final_authorization: auth, cited_evidence: int(o.cited_evidence), versions: record(o.versions, 20, 80), disclosures: strList(o.disclosures, 20, 400),
    unavailable: arr(o.unavailable, 30, x => { const u = obj(x, ["tool", "step_id", "reason_code", "message"]); return { tool: u.tool === null ? null : lit(u.tool, TOOLS), step_id: nstr(u.step_id, 3), reason_code: str(u.reason_code, 64), message: str(u.message, 300) }; }) };
}

// ---------------------------------------------------------------------------------------------------------------------------- usage / delete / citation / error
export interface UsageRecord { usage_id: string; kind: "PLAN" | "ANSWER" | "CITATION"; status: string; ai_mode: "MOCK" | "NO_AI"; provider_id: string; model_version: string | null; tool_calls: number; evidence_items: number; claims: number; input_tokens: number; output_tokens: number; cost_micros: number; at: string }
export interface Usage { spend: { unit: "SYNTHETIC_MICRO_UNITS"; day: string; month: string; day_spent: number; day_reserved: number; day_cap: number; month_spent: number; month_reserved: number; month_cap: number };
  requests_last_minute: number; in_flight: number; active_sessions: number; recent: UsageRecord[]; budget_version: string }
export function parseUsage(v: unknown): Usage {
  const o = obj(v, ["schema_version", "budget_version", "spend", "requests_last_minute", "in_flight", "active_sessions", "recent", "stores_prompts_or_source_text"]);
  if (o.schema_version !== SCHEMA || o.stores_prompts_or_source_text !== false) throw new Error("usage envelope");
  const s = obj(o.spend, ["unit", "day", "month", "day_spent", "day_reserved", "day_cap", "month_spent", "month_reserved", "month_cap"]);
  const recent = arr(o.recent, 50, (x): UsageRecord => {
    const r = obj(x, ["usage_id", "kind", "status", "ai_mode", "provider_id", "model_version", "prompt_version", "policy_version", "planner_version", "tool_calls", "evidence_items", "claims", "input_tokens", "output_tokens", "cost_micros", "at"]);
    return { usage_id: pat(r.usage_id, RE.usage, 40), kind: lit(r.kind, ["PLAN", "ANSWER", "CITATION"] as const), status: lit(r.status, ["COMPLETED", "FALLBACK", "FAILED", "REFUSED", "RESERVED", "EXPIRED_CHARGED"] as const), ai_mode: lit(r.ai_mode, ["MOCK", "NO_AI"] as const),
      provider_id: str(r.provider_id, 60), model_version: nstr(r.model_version, 80), tool_calls: int(r.tool_calls), evidence_items: int(r.evidence_items), claims: int(r.claims), input_tokens: int(r.input_tokens), output_tokens: int(r.output_tokens), cost_micros: int(r.cost_micros), at: inst(r.at) };
  });
  return { budget_version: str(o.budget_version, 40), requests_last_minute: int(o.requests_last_minute), in_flight: int(o.in_flight), active_sessions: int(o.active_sessions), recent,
    spend: { unit: lit(s.unit, ["SYNTHETIC_MICRO_UNITS"] as const), day: str(s.day, 20), month: str(s.month, 20), day_spent: int(s.day_spent), day_reserved: int(s.day_reserved), day_cap: int(s.day_cap), month_spent: int(s.month_spent), month_reserved: int(s.month_reserved), month_cap: int(s.month_cap) } };
}
export function parseDelete(v: unknown): { deleted: boolean } {
  const o = obj(v, ["schema_version", "deleted", "spend_counters_reset"]);
  if (o.schema_version !== SCHEMA || o.spend_counters_reset !== false) throw new Error("delete envelope");
  return { deleted: bool(o.deleted) };
}
export interface Citation { session_id: string; checked_at: string; source_ref: SourceRef; rights: Rights }
export function parseCitation(v: unknown): Citation {
  const o = obj(v, ["schema_version", "session_id", "checked_at", "source_ref", "rights"]);
  if (o.schema_version !== SCHEMA) throw new Error("schema");
  return { session_id: pat(o.session_id, RE.session, 40), checked_at: inst(o.checked_at), source_ref: parseSourceRef(o.source_ref), rights: parseRights(o.rights) };
}
/** The only structured error shape: {detail:{schema_version:"P19_V1", code}}. Anything else yields code=null (a generic failure by HTTP status). */
export function parseErrorCode(v: unknown): ErrorCode | null {
  try { const d = obj(obj(v, ["detail"]).detail, ["schema_version", "code"]); return d.schema_version === SCHEMA && typeof d.code === "string" && (ERROR_CODES as readonly string[]).includes(d.code) ? (d.code as ErrorCode) : null; } catch { return null; }
}
