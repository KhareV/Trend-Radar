/** Human wording for every typed state. No server text is ever promoted into a label: only the closed enums from the contract map to the strings below. */
import { AssistantApiError } from "./api";
import type { ClaimType, CoverageState, ErrorCode, Fallback, ToolId } from "./contract";
import type { FieldId } from "./form";

export const words = (s: string | null | undefined): string => (s ?? "").replaceAll("_", " ").toLowerCase().replace(/^./, c => c.toUpperCase());

export const CLAIM_LABEL: Record<ClaimType, { name: string; group: "FACT" | "UNVERIFIED" | "INTERPRETATION"; help: string }> = {
  VERIFIED_SOURCE: { name: "Verified source", group: "FACT", help: "Stated by a retrieved, rights-checked source passage." },
  QUANT_MEASUREMENT: { name: "Quantitative measurement", group: "FACT", help: "A measurement from the cited records and method. Check its unit, period and provenance; it is not a forecast." },
  UNVERIFIED_REPORT: { name: "Unverified report", group: "UNVERIFIED", help: "Reported by a source but not independently verified." },
  MODEL_INFERENCE: { name: "Model inference", group: "INTERPRETATION", help: "An interpretation from cited evidence. Check its extraction or model provenance; it is not a documented fact." },
  RESEARCH_HYPOTHESIS: { name: "Research hypothesis", group: "INTERPRETATION", help: "A hypothesis to investigate. Not a documented fact, not a forecast, not causal." },
};
export const SIDE_LABEL = { SUPPORTING: "Supporting", CONTRADICTING: "Contradicting", CONTEXT: "Context" } as const;
export const COVERAGE_TEXT: Record<CoverageState, string> = {
  AVAILABLE: "Available", PARTIAL: "Partial: some items were not available", UNAVAILABLE: "Unavailable", NOT_CONNECTED: "Not connected (no source for this tool)", RIGHTS_WITHHELD: "Withheld by source rights", STALE: "Stale", ERROR: "Error while reading", DISABLED: "Disabled", NOT_RUN: "Not run",
};
export const TOOL_LABEL: Record<ToolId, string> = {
  search_screen_ast: "Screen the pinned generation", get_stock_evidence: "Stock evidence", get_issuer_financials: "Issuer financials", get_event_evidence: "Event evidence", get_public_sources: "Public sources", get_coverage: "Coverage",
  get_relationships: "Relationships (optional P13)", get_watchlist_alerts: "Workspace alerts (optional P14)", run_existing_research: "Stored research result (optional P16)", read_event_studies: "Event-study result (optional P17)",
};
export const FALLBACK_TEXT: Record<Fallback, string> = {
  PROVIDER_RATE_LIMITED: "The local model was rate limited, so a deterministic evidence-only answer is shown. Nothing interpretive was added.",
  PROVIDER_ERROR: "The local model failed, so a deterministic evidence-only answer is shown. Nothing interpretive was added.",
  PROVIDER_TIMEOUT: "The local model timed out, so a deterministic evidence-only answer is shown. Nothing interpretive was added.",
  INVALID_MODEL_OUTPUT: "The local model returned an invalid structure and it was discarded. A deterministic evidence-only answer is shown.",
  BUDGET_EXHAUSTED: "The (synthetic) model budget is exhausted, so a deterministic evidence-only answer is shown. No model was called.",
  NO_CONSENT: "You did not choose the local model option, so this is a deterministic evidence-only answer.",
  NO_AI_MODE: "This server runs without any AI (NO_AI), so this is a deterministic evidence-only answer.",
  PROVIDER_DISABLED: "No model provider is enabled, so this is a deterministic evidence-only answer.",
};
export const REASON_TEXT: Record<string, string> = {
  PHASE_NOT_ACCEPTED: "its prerequisite phase is not accepted here", CAPABILITY_DISABLED: "the optional capability is not enabled", CONSENT_REQUIRED: "it needs a consent option you did not choose", IDENTITY_UNRESOLVED: "the security reference could not be resolved to a known listing",
  NO_PUBLISHED_GENERATION: "no complete scan generation is published", GENERATION_NOT_KNOWN_AT_CUTOFF: "no generation was known at the evidence cutoff", STORE_UNAVAILABLE: "its store is unavailable", FIXTURE_WORKSPACE_UNCONFIGURED: "no disposable fixture workspace is bound on the server",
  NOT_REQUESTED: "it was not requested for this mode", SELECTOR_UNAVAILABLE: "its selector is unavailable", PREREQUISITES_NOT_ACCEPTED: "mandatory prerequisites are not accepted",
};
export const reason = (code: string | null | undefined): string => (code ? (REASON_TEXT[code] ?? words(code).toLowerCase()) : "no reason given");

export interface UiError { text: string; field: FieldId | null; kind: string; code: ErrorCode | null; denied: boolean; clearSensitive: boolean }
const CODE_TEXT: Partial<Record<ErrorCode, { text: string; field?: FieldId }>> = {
  ASSISTANT_DISABLED: { text: "Ask TrendRadar is switched off on this server. This request was refused and local research results were cleared. Earlier retained plans follow their expiry and deletion policy." },
  BAD_CONTENT_LENGTH: { text: "The request was malformed and was refused." }, LENGTH_REQUIRED: { text: "The request was malformed and was refused." }, BODY_TOO_LARGE: { text: "The request was too large. Shorten the question or the notes.", field: "question" },
  JSON_REQUIRED: { text: "The request was malformed and was refused." }, INVALID_REQUEST: { text: "The server rejected the request as invalid. Check each field below." },
  SECRET_DETECTED: { text: "The server found something that looks like a secret or credential, rejected the request and did not store or echo it. Free-text fields were cleared; re-enter them without secrets.", field: "question" },
  PERSONAL_DATA_DETECTED: { text: "The server found what looks like personal data (an e-mail address, phone number or tax id), rejected the request and did not store or echo it. Free-text fields were cleared; re-enter them without personal data.", field: "question" },
  INVALID_COMBINATION: { text: "That combination of mode and context is not allowed: sector filters apply to Discover only and require exact published sector labels (finer industry labels are unavailable). Selected Discover securities must resolve. Explain takes at most 3 securities, Investigate at most 5, and the evidence cutoff cannot be later than the as-of instant.", field: "mode" },
  AS_OF_IN_FUTURE: { text: "The as-of instant is in the future according to the server clock.", field: "as-of" },
  AS_OF_BEFORE_ANY_GENERATION: { text: "No scan generation was published at or before that as-of instant. Choose a later instant or leave it empty.", field: "as-of" },
  NO_PUBLISHED_GENERATION: { text: "No complete scan generation is published, so there is nothing to examine. The deterministic workstation shows the same state." },
  MODE_UNAVAILABLE: { text: "That mode is unavailable on this server. Choose another mode.", field: "mode" }, PREREQUISITES_NOT_ACCEPTED: { text: "Mandatory prerequisites for the assistant are not accepted on this server. Nothing can run." },
  SESSION_NOT_FOUND: { text: "That plan no longer exists on the server (it was deleted, answered without retention, or never existed). Build a new plan." },
  SESSION_EXPIRED: { text: "That plan expired. Build a new plan; nothing was executed." }, PLAN_MISMATCH: { text: "The plan changed on the server and no longer matches. Nothing was executed; build a new plan." },
  ALREADY_ANSWERED: { text: "This plan has already been answered. Build a new plan to ask again." }, CITATION_NOT_FOUND: { text: "That citation is no longer available or no longer authorized." },
  RATE_LIMITED: { text: "Too many requests in the last minute. Nothing was run; wait a moment and try again." }, CONCURRENCY_LIMITED: { text: "The assistant is busy with other requests. Nothing was run; try again shortly." },
  SESSION_LIMIT: { text: "The server holds as many plans as it allows. Delete a plan or wait for one to expire, then try again." },
  STORE_UNAVAILABLE: { text: "The assistant's session store is unavailable. No answer or deletion is confirmed." }, STORE_TAMPERED: { text: "The server refused a session-store integrity check. No answer or deletion is confirmed; reload status before retrying." },
  REQUEST_TIMEOUT: { text: "The server time limit was reached. No answer was served; reload status before retrying." },
  WORKSPACE_REBOUND: { text: "The server's fixture workspace changed after this plan was created. Previous research results were cleared. Reload status and build a new plan." },
  CAPABILITY_SCOPE_CHANGED: { text: "Available research capabilities changed after this plan was created. Previous research results were cleared. Reload status and build a new plan." },
  ASSISTANT_INTERNAL_ERROR: { text: "The assistant request failed. No answer or deletion is confirmed; try again later." }, INVALID_RESPONSE_CONTRACT: { text: "The server could not produce a valid answer for this request. Nothing is shown." },
};
const KIND_TEXT: Record<string, string> = {
  OFFLINE: "You appear to be offline or the server is unreachable. The request could not be confirmed; results already on screen are STALE and cannot be re-verified.",
  TIMEOUT: "The server did not answer in time. The result is unknown: check the usage panel before trying again.",
  DENIED: "The server denied access. Everything on this page was cleared.", REJECTED: "The server rejected that request.", NOT_FOUND: "That item does not exist on the server.", CONFLICT: "That step is not allowed in the plan's current state.",
  EXPIRED: "That item has expired.", BUSY: "The assistant is busy or rate limited. Nothing was run; try again shortly.", UNAVAILABLE: "The assistant is temporarily unavailable. Nothing was run.", SERVER: "The server failed to handle the request. Nothing is shown from it.",
  INVALID_RESPONSE: "The server's answer did not match the published contract and was discarded. Nothing from it is shown.",
};
export function describeError(e: unknown): UiError {
  if (!(e instanceof AssistantApiError)) return { text: "Unexpected error. Nothing is shown from it.", field: null, kind: "SERVER", code: null, denied: false, clearSensitive: false };
  const entry = e.code ? CODE_TEXT[e.code] : undefined;
  let text = entry?.text ?? KIND_TEXT[e.kind] ?? KIND_TEXT.SERVER;
  if (e.kind === "BUSY" && e.retryAfter) text += ` The server suggests waiting about ${e.retryAfter} s.`;
  return { text, field: entry?.field ?? null, kind: e.kind, code: e.code, denied: e.kind === "DENIED" || e.code === "WORKSPACE_REBOUND" || e.code === "CAPABILITY_SCOPE_CHANGED" || e.code === "STORE_TAMPERED", clearSensitive: e.code === "SECRET_DETECTED" || e.code === "PERSONAL_DATA_DETECTED" };
}
