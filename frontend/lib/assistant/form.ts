/** Draft -> ResearchRequest. The draft keeps RAW text for every field (numbers / instants are never coerced while typing); validation produces NAMED problems, each tied to a field id so the page can show the message and focus the field.
 *  The server remains the authority (it re-validates, screens for secrets and personal data); these checks only mirror its shape so the user is told before a round trip. */
import { HORIZONS, MODES, RE, RISKS, SOURCE_PRIORITIES, type Capabilities, type Horizon, type Mode, type ResearchRequest, type Risk, type SourcePriority } from "./contract";

export interface Draft {
  question: string; mode: Mode; horizon: "" | Horizon; sectors: string; excluded: string; priorities: SourcePriority[]; risk: "" | Risk; securities: string;
  asOf: string; cutoff: string; notes: string; aiProcessing: boolean; workspaceAlerts: boolean; retainSession: boolean;
}
export const EMPTY_DRAFT: Draft = { question: "", mode: "DISCOVER", horizon: "", sectors: "", excluded: "", priorities: [], risk: "", securities: "", asOf: "", cutoff: "", notes: "", aiProcessing: false, workspaceAlerts: false, retainSession: true };
export type FieldId = "question" | "mode" | "horizon" | "sectors" | "excluded" | "priorities" | "risk" | "securities" | "as-of" | "cutoff" | "notes" | "consent-ai" | "consent-alerts";
/** `message` continues the field's name ("Research question" + "is required: ..."); a `full` message is already a complete sentence (from the server) and is shown as is. */
export interface Problem { field: FieldId; message: string; full?: boolean }
export const problemText = (p: Problem): string => (p.full ? p.message : `${FIELD_LABEL[p.field]} ${p.message}`);
export const FIELD_LABEL: Record<FieldId, string> = { question: "Research question", mode: "Task mode", horizon: "Horizon", sectors: "Sectors", excluded: "Excluded industries", priorities: "Source priorities", risk: "Risk emphasis", securities: "Securities",
  "as-of": "As-of instant", cutoff: "Evidence cutoff", notes: "Analyst notes", "consent-ai": "Local model option", "consent-alerts": "Workspace alerts option" };
export const MODE_INFO: Record<Mode, { label: string; blurb: string }> = {
  DISCOVER: { label: "Discover", blurb: "Screen the pinned scan generation with a typed rule and examine the top results. Sector filters apply here only." },
  INVESTIGATE: { label: "Investigate", blurb: "Collect evidence, financials, events and public sources for up to 5 named securities." },
  EXPLAIN: { label: "Explain", blurb: "Explain what the retrieved evidence says about up to 3 named securities, separating documented facts from interpretation." },
  MONITOR: { label: "Monitor", blurb: "Review existing alerts of a disposable fixture workspace (read-only). Designing or sending alerts is not done here." },
};
/** Strict instants: an explicit UTC offset is mandatory, exactly as the server requires. */
const INSTANT = /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::(\d\d)(\.\d{1,6})?)?(Z|[+-]\d\d:\d\d)$/;
export function instantProblem(raw: string): string | null {
  const m = INSTANT.exec(raw.trim());
  if (!m) return "must be an ISO instant WITH an explicit offset, for example 2026-10-30T10:00:00Z or 2026-10-30T15:30:00+05:30 (no offset, date-only and numeric timestamps are rejected).";
  const [, y, mo, d, h, mi, s] = m;
  const date = new Date(Date.UTC(+y, +mo - 1, +d));
  if (date.getUTCFullYear() !== +y || date.getUTCMonth() !== +mo - 1 || date.getUTCDate() !== +d || +h > 23 || +mi > 59 || (s !== undefined && +s > 59)) return "is not a real calendar instant.";
  if (m[8] !== "Z" && (+m[8].slice(1, 3) > 23 || +m[8].slice(4, 6) > 59)) return "has an impossible UTC offset.";
  return Number.isFinite(Date.parse(raw.trim())) ? null : "is not a real calendar instant.";
}
export const instantMs = (raw: string): number => Date.parse(raw.trim());
/** Securities split on commas / whitespace (the server's reference alphabet has neither). Labels split on semicolons / newlines (labels may contain commas). */
export const splitRefs = (raw: string): string[] => raw.split(/[\s,]+/).map(x => x.trim()).filter(Boolean);
export const splitLabels = (raw: string): string[] => raw.split(/[;\n]+/).map(x => x.trim()).filter(Boolean);
export const joinRefs = (items: string[]): string => items.join(", ");
export const joinLabels = (items: string[]): string => items.join("; ");
export function toggleToken(raw: string, token: string, split: (r: string) => string[], join: (i: string[]) => string): string {
  const items = split(raw);
  return join(items.includes(token) ? items.filter(x => x !== token) : [...items, token]);
}

export interface Built { problems: Problem[]; request: ResearchRequest | null }
/** What the draft may do given the server's capabilities: a disabled mode cannot be submitted, whatever the radio shows. */
export function validateDraft(d: Draft, caps: Capabilities | null, limits?: { question: number; notes: number }): Built {
  const problems: Problem[] = [];
  const add = (field: FieldId, message: string) => problems.push({ field, message });
  const maxQ = limits?.question ?? caps?.limits.max_question_chars ?? 1000, maxN = limits?.notes ?? caps?.limits.max_context_notes_chars ?? 1000;
  const question = d.question.trim();
  if (question.length < 3) add("question", "is required: write at least 3 characters.");
  else if (question.length > maxQ) add("question", `is too long: ${question.length} of ${maxQ} characters.`);
  if (!(MODES as readonly string[]).includes(d.mode)) add("mode", "must be one of Discover, Investigate, Explain or Monitor.");
  const modeStatus = caps?.modes.find(m => m.mode === d.mode);
  if (caps && modeStatus && !modeStatus.available) add("mode", `"${MODE_INFO[d.mode].label}" is unavailable on this server (${(modeStatus.reason_code ?? "not enabled").replaceAll("_", " ").toLowerCase()}). Choose another mode.`);
  const securities = splitRefs(d.securities), sectors = splitLabels(d.sectors), excluded = splitLabels(d.excluded);
  const bad = securities.filter(x => !RE.securityRef.test(x));
  if (bad.length) add("securities", "contains an invalid entry: use letters, digits and & . _ : - only (max 40 characters), separated by commas or spaces.");
  if (securities.length > 25) add("securities", `accepts at most 25 entries; ${securities.length} entered.`);
  if (new Set(securities).size !== securities.length) add("securities", "lists a security twice. Remove the duplicate.");
  if (d.mode === "EXPLAIN" && securities.length > 3) add("securities", `for Explain accepts at most 3 entries; ${securities.length} entered.`);
  if (d.mode === "INVESTIGATE" && securities.length > 5) add("securities", `for Investigate accepts at most 5 entries; ${securities.length} entered.`);
  for (const [field, list] of [["sectors", sectors], ["excluded", excluded]] as const) {
    const badLabel = list.find(x => !RE.label.test(x));
    if (badLabel) add(field, "contains an invalid entry: letters, digits, spaces and & / , . ( ) - only (max 64 characters). Separate entries with semicolons.");
    if (list.length > 10) add(field, `accepts at most 10 entries; ${list.length} entered.`);
    if (new Set(list).size !== list.length) add(field, "lists an entry twice. Remove the duplicate.");
    if (list.length && d.mode !== "DISCOVER") add(field, `narrow a Discover screen only. Clear this field or switch to Discover.`);
  }
  if (sectors.some(s => excluded.includes(s))) add("excluded", "lists a sector that is also included. A sector cannot be both included and excluded.");
  if (d.asOf.trim()) { const p = instantProblem(d.asOf); if (p) add("as-of", p); }
  if (d.cutoff.trim()) { const p = instantProblem(d.cutoff); if (p) add("cutoff", p); }
  if (d.asOf.trim() && d.cutoff.trim() && !problems.some(p => p.field === "as-of" || p.field === "cutoff") && instantMs(d.cutoff) > instantMs(d.asOf)) add("cutoff", "cannot be later than the as-of instant.");
  if (d.notes.length > maxN) add("notes", `are too long: ${d.notes.length} of ${maxN} characters.`);
  if (d.workspaceAlerts && d.mode !== "MONITOR") add("consent-alerts", "can be read in Monitor mode only. Uncheck this option or choose Monitor.");
  if (d.aiProcessing && caps?.ai_mode === "NO_AI") add("consent-ai", "is unavailable: no local model is configured on this server (NO_AI). Uncheck it; the evidence-only answer needs no model.");
  if (problems.length) return { problems, request: null };
  const hasContext = !!(d.horizon || sectors.length || excluded.length || d.priorities.length || d.risk || d.cutoff.trim() || d.notes.trim());
  return { problems, request: {
    question, mode: d.mode, selected_universe: securities.length ? securities : null, as_of: d.asOf.trim() || null,
    additional_context: hasContext ? { horizon: d.horizon || null, sectors, excluded_industries: excluded, source_priorities: d.priorities, risk_emphasis: d.risk || null, securities: [], cutoff: d.cutoff.trim() || null, notes: d.notes.trim() ? d.notes : null } : null,
    consent_flags: { ai_processing: d.aiProcessing, workspace_alerts: d.workspaceAlerts, retain_session: d.retainSession },
  } };
}
/** Which fields of a draft shape a compiled plan: any edit here ends the plan, its answer and every request in flight. */
export function planKey(d: Draft): string {
  return JSON.stringify([d.question.trim(), d.mode, d.horizon, splitLabels(d.sectors), splitLabels(d.excluded), [...d.priorities].sort(), d.risk, splitRefs(d.securities), d.asOf.trim(), d.cutoff.trim(), d.notes, d.aiProcessing, d.workspaceAlerts, d.retainSession]);
}
export { HORIZONS, MODES, RISKS, SOURCE_PRIORITIES };
