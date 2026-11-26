import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { ensureFixtures } from "../v2-assistant-browser/fixtures";
import { parseCapabilities } from "../../lib/assistant/contract";
import { EMPTY_DRAFT, instantProblem, planKey, splitLabels, splitRefs, toggleToken, joinRefs, validateDraft, type Draft } from "../../lib/assistant/form";
test.setTimeout(300000);
// eslint-disable-next-line @typescript-eslint/no-explicit-any
let fx: any;
test.beforeAll(() => { fx = JSON.parse(readFileSync(ensureFixtures(), "utf8")); });
const d = (p: Partial<Draft>): Draft => ({ ...EMPTY_DRAFT, question: "Which names screen well?", ...p });
const fields = (draft: Draft, caps = null as ReturnType<typeof parseCapabilities> | null) => validateDraft(draft, caps).problems.map(p => p.field);

test("a valid minimal draft builds exactly the contract's request, and nothing else", () => {
  const b = validateDraft(d({}), null);
  expect(b.problems).toEqual([]);
  expect(b.request).toEqual({ question: "Which names screen well?", mode: "DISCOVER", selected_universe: null, as_of: null, additional_context: null, consent_flags: { ai_processing: false, workspace_alerts: false, retain_session: true } });
  expect(Object.keys(b.request!).sort()).toEqual(["additional_context", "as_of", "consent_flags", "mode", "question", "selected_universe"]);
});
test("optional context is sent only when something was entered; notes are passed through verbatim for the server to screen and discard", () => {
  const b = validateDraft(d({ horizon: "LONG", risk: "HIGH", priorities: ["OFFICIAL_MACRO"], sectors: "Technology; Financial Services", excluded: "Utilities", cutoff: "2026-10-29T10:00:00Z", asOf: "2026-10-30T10:00:00Z", notes: "n", securities: "AAA, BBB" }), null);
  expect(b.problems).toEqual([]);
  expect(b.request!.additional_context).toEqual({ horizon: "LONG", sectors: ["Technology", "Financial Services"], excluded_industries: ["Utilities"], source_priorities: ["OFFICIAL_MACRO"], risk_emphasis: "HIGH", securities: [], cutoff: "2026-10-29T10:00:00Z", notes: "n" });
  expect(b.request!.selected_universe).toEqual(["AAA", "BBB"]); expect(b.request!.as_of).toBe("2026-10-30T10:00:00Z");
});
test("each invalid field produces a NAMED problem tied to that field, with the raw text preserved in the draft", () => {
  expect(fields(d({ question: "  " }))).toEqual(["question"]);
  expect(fields(d({ question: "ab" }))).toEqual(["question"]);
  expect(fields(d({ question: "x".repeat(1001) }))).toEqual(["question"]);
  expect(fields(d({ securities: "AAA,$bad" }))).toEqual(["securities"]);
  expect(fields(d({ securities: "AAA AAA" }))).toEqual(["securities"]);
  expect(fields(d({ securities: Array.from({ length: 26 }, (_, i) => `S${i}`).join(" ") }))).toEqual(["securities"]);
  expect(fields(d({ sectors: "Tech;Tech" }))).toEqual(["sectors"]);
  expect(fields(d({ sectors: "<script>" }))).toEqual(["sectors"]);
  expect(fields(d({ sectors: "A;B;C;D;E;F;G;H;I;J;K" }))).toEqual(["sectors"]);
  expect(fields(d({ sectors: "Tech", excluded: "Tech" }))).toEqual(["excluded"]);
  expect(fields(d({ asOf: "2026-10-30" }))).toEqual(["as-of"]);
  expect(fields(d({ asOf: "2026-10-30T10:00:00" }))).toEqual(["as-of"]);
  expect(fields(d({ cutoff: "1793536200" }))).toEqual(["cutoff"]);
  expect(fields(d({ notes: "n".repeat(1001) }))).toEqual(["notes"]);
  for (const p of validateDraft(d({ asOf: "yesterday" }), null).problems) expect(p.message).toContain("explicit offset");
});
test("mode rules mirror the server: sector filters are Discover-only; Explain takes 3, Investigate 5; alerts are Monitor-only", () => {
  expect(fields(d({ mode: "INVESTIGATE", sectors: "Tech" }))).toEqual(["sectors"]);
  expect(fields(d({ mode: "EXPLAIN", excluded: "Tech" }))).toEqual(["excluded"]);
  expect(fields(d({ mode: "EXPLAIN", securities: "A B C D" }))).toEqual(["securities"]);
  expect(fields(d({ mode: "EXPLAIN", securities: "A B C" }))).toEqual([]);
  expect(fields(d({ mode: "INVESTIGATE", securities: "A B C D E F" }))).toEqual(["securities"]);
  expect(fields(d({ mode: "INVESTIGATE", securities: "A B C D E" }))).toEqual([]);
  expect(fields(d({ mode: "DISCOVER", workspaceAlerts: true }))).toEqual(["consent-alerts"]);
  expect(fields(d({ mode: "MONITOR", workspaceAlerts: true }))).toEqual([]);
});
test("instants: the offset is mandatory and the calendar is real; the cutoff may not exceed the as-of", () => {
  for (const ok of ["2026-10-30T10:00:00Z", "2026-10-30T10:00Z", "2026-10-30T15:30:00+05:30", "2026-10-30T10:00:00.123456Z"]) expect(instantProblem(ok), ok).toBeNull();
  for (const bad of ["2026-10-30T10:00:00", "2026-10-30", "2026-02-30T10:00:00Z", "2026-13-01T10:00:00Z", "2026-10-30T24:00:00Z", "2026-10-30T10:00:00+25:00", "2026-10-30T10:61:00Z", "now", "", "1793536200", "2026-10-30 10:00:00Z"]) expect(instantProblem(bad), bad).not.toBeNull();
  expect(fields(d({ asOf: "2026-10-30T10:00:00Z", cutoff: "2026-10-30T11:00:00Z" }))).toEqual(["cutoff"]);
  expect(fields(d({ asOf: "2026-10-30T10:00:00Z", cutoff: "2026-10-30T15:30:00+05:30" }))).toEqual([]);     // equal instants in different offsets
});
test("capabilities gate the form: a disabled mode and an unavailable model cannot be submitted", () => {
  const core = parseCapabilities(fx.capabilities_core), noai = parseCapabilities(fx.capabilities_noai), full = parseCapabilities(fx.capabilities);
  expect(fields(d({ mode: "MONITOR" }), core)).toEqual(["mode"]);
  expect(validateDraft(d({ mode: "MONITOR" }), core).problems[0].message).toContain("unavailable");
  expect(fields(d({ mode: "MONITOR" }), full)).toEqual([]);
  expect(fields(d({ aiProcessing: true }), noai)).toEqual(["consent-ai"]);
  expect(fields(d({ aiProcessing: true }), full)).toEqual([]);
  expect(fields(d({ question: "x".repeat(full.limits.max_question_chars + 1) }), full)).toEqual(["question"]);
});
test("every context edit changes the plan key, including existing notes, and token toggles keep the text form", () => {
  const base = d({ securities: "AAA" });
  expect(planKey(base)).toBe(planKey({ ...base, securities: "AAA, " })); expect(planKey(base)).not.toBe(planKey({ ...base, notes: "x" }));       // adding notes changes the plan's "notes received" statement
  for (const change of [{ question: "Other?" }, { mode: "EXPLAIN" as const }, { securities: "BBB" }, { horizon: "SHORT" as const }, { asOf: "2026-10-30T10:00:00Z" }, { aiProcessing: true }, { retainSession: false }, { priorities: ["LICENSED_NEWS" as const] }]) expect(planKey({ ...base, ...change })).not.toBe(planKey(base));
  expect(planKey({ ...base, notes: "a" })).not.toBe(planKey({ ...base, notes: "b" }));
  expect(toggleToken("AAA, BBB", "AAA", splitRefs, joinRefs)).toBe("BBB"); expect(toggleToken("AAA", "CCC", splitRefs, joinRefs)).toBe("AAA, CCC");
  expect(splitLabels("Financial Services; Tech\nUtilities;")).toEqual(["Financial Services", "Tech", "Utilities"]);
});
test("validation errors name the field without copying a potentially sensitive invalid entry", () => {
  const marker = "password=fixture-private-marker";
  const result = validateDraft(d({ sectors: marker, securities: marker }), null);
  expect(result.problems.map(problem => problem.field)).toEqual(["securities", "sectors"]);
  expect(JSON.stringify(result.problems)).not.toContain(marker);
});
