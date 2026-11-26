import { expect, test } from "@playwright/test";
import { mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { qualityNotices, type StockEvidence } from "../../lib/v2/evidence";
import { REASONS, STAND_IN_NOTE, legacyStateText, why } from "../../lib/v2/reasons";

// P21: a warning the backend raises must reach the reader. These are the presentation-side guarantees; the live browser journeys (J1, J10) prove the same on the real stack.

const CODE = "([A-Z][A-Z0-9]*_[A-Z0-9_]{5,})";
const EXTRACTORS = [new RegExp(`(?:reason|reasons|why)\\w*\\W{1,6}["']${CODE}["']`, "g"), new RegExp(`return\\s+[^,\\n]+,\\s*["']${CODE}["']`, "g"), new RegExp(`\\.append\\(\\s*["']${CODE}["']\\s*\\)`, "g"),
  // shapes found by the final review: `reason or "X"`, `else "X"`, `(None, "X")` and `None, "X"` tuples
  new RegExp(`\\breasons?\\s+or\\s+["']${CODE}["']`, "g"), new RegExp(`reason[^\\n]*\\belse\\s+["']${CODE}["']`, "g"), new RegExp(`\\(\\s*None\\s*,\\s*["']${CODE}["']\\s*\\)`, "g"), new RegExp(`reason[^\\n]*\\bNone\\s*,\\s*["']${CODE}["']`, "g")];

/** Reason-like codes in the backend modules whose codes the evidence, compare and market pages render through why(). Other modules label their own codes; they are NOT covered here. */
export function reasonCodesIn(dir: string): string[] {
  const codes = new Set<string>();
  for (const file of readdirSync(dir).filter(f => f.endsWith(".py"))) {
    const text = readFileSync(join(dir, file), "utf8");
    for (const re of EXTRACTORS) for (const m of text.matchAll(re)) codes.add(m[1]);
  }
  return [...codes].sort();
}
const backendReasonCodes = () => ["analytics", "quant"].flatMap(d => reasonCodesIn(join(__dirname, "../../../backend/app", d)));

test("every reason code in the analytics and quant modules has a plain-language label, and the fallback still shows an unlabelled one", () => {
  const codes = backendReasonCodes();
  expect(codes.length).toBeGreaterThan(40);
  expect(codes.filter(c => !(c in REASONS)), "backend reason code without a label: add it to lib/v2/reasons.ts").toEqual([]);
  for (const code of codes) { const label = why(code); expect(label.length, code).toBeGreaterThan(12); expect(label, code).not.toMatch(/_|^[A-Z0-9 ]+$/); }       // readable text, never a raw SCREAMING_CODE
});

test("the extractor itself finds every code shape (a seeded fake code must be seen, or the ratchet is blind)", () => {
  const dir = mkdtempSync(join(tmpdir(), "tr-p21-codes-"));
  try {
    writeFileSync(join(dir, "fake.py"), [
      'def a(x):\n    return None, "NEW_CODE_XYZ_ONE"',
      'def b(r):\n    r.append("NEW_CODE_XYZ_TWO")',
      'out = {"reason": "NEW_CODE_XYZ_THREE"}',
      'x = "NOT_A_REASON_JUST_A_CONSTANT"',
      'def c(reason):\n    return reason or "NEW_CODE_XYZ_FOUR"',
      'def d(v):\n    reason = v if v else "NEW_CODE_XYZ_FIVE"',
      'def d2(v):\n    mode = "NOT_A_REASON_EITHER" if v else "NOR_IS_THIS_ONE"',
      'def e():\n    return (None, "NEW_CODE_XYZ_SIX")',
      'def f(v):\n    value, reason = None, "NEW_CODE_XYZ_SEVEN"',
    ].join("\n"));
    expect(reasonCodesIn(dir)).toEqual(["NEW_CODE_XYZ_FIVE", "NEW_CODE_XYZ_FOUR", "NEW_CODE_XYZ_ONE", "NEW_CODE_XYZ_SEVEN", "NEW_CODE_XYZ_SIX", "NEW_CODE_XYZ_THREE", "NEW_CODE_XYZ_TWO"]);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test("an unknown future code and hostile keys are shown as text and cannot reach Object.prototype", () => {
  expect(why("SOME_FUTURE_REASON_CODE")).toBe("some future reason code");
  expect(why("__proto__")).toBe("__proto__".toLowerCase().replaceAll("_", " "));
  expect(why("constructor")).toBe("constructor");
  expect(why(null)).toBe("");
});

function evidence(overrides: Record<string, unknown> = {}): StockEvidence {
  return { evidence_state: { messages: [] }, price_basis: "RECONSTRUCTED_AS_KNOWN", factors: [],
    legacy_score: { method_id: "legacy_v1", status: "AVAILABLE", reason: null, published_composite: 60, recomputed_total: 60, contribution_sum: 0, residual: 0, reproduces_published: true, neutral_fallback_weight: 0, headline_contradictions: [] },
    candidate_score: { status: "SHADOW" }, price_series: { state: "CURRENT", bars: [1], price_basis: "x", last_price_matches_chart_close: true, last_bar_date: "2025-02-11", as_of_session_date: "2025-02-11" },
    risk: { status: "AVAILABLE" }, transitions: { state: "UNAVAILABLE", reason: null }, ...overrides } as unknown as StockEvidence;
}

test("a published composite the factor rows do not reproduce is presented with both numbers", () => {
  const notices = qualityNotices(evidence({ legacy_score: { method_id: "legacy_v1", status: "MISMATCH", reason: "PUBLISHED_COMPOSITE_NOT_REPRODUCED", published_composite: 60, recomputed_total: 62.6, contribution_sum: 62.601, residual: -0.001,
    reproduces_published: false, neutral_fallback_weight: 0.1, headline_contradictions: [] } }));
  const n = notices.find(x => x.id === "score-mismatch");
  expect(n, JSON.stringify(notices.map(x => x.id))).toBeTruthy();
  expect(n!.severity).toBe("warn");
  expect(n!.text).toContain("60.00"); expect(n!.text).toContain("62.60"); expect(n!.text).toContain("does not reproduce");
});

test("each degraded backend state yields a visible notice and a clean state yields none", () => {
  const clean = qualityNotices(evidence({ legacy_score: { method_id: "legacy_v1", status: "UNAVAILABLE", reason: null, published_composite: 60, recomputed_total: null, contribution_sum: null, residual: null, reproduces_published: null, neutral_fallback_weight: 0, headline_contradictions: [] } }))
    .map(n => n.id).filter(id => id !== "no-factors");
  expect(clean).toEqual([]);
  const ids = (o: Record<string, unknown>) => qualityNotices(evidence(o)).map(n => n.id);
  expect(ids({ price_series: { state: "STALE", bars: [1], price_basis: "x", last_price_matches_chart_close: true, last_bar_date: "2025-01-01", as_of_session_date: "2025-02-11" } })).toContain("stale-chart");
  expect(ids({ price_series: { state: "CURRENT", bars: [1], price_basis: "x", last_price_matches_chart_close: false, last_bar_date: "2025-02-11", as_of_session_date: "2025-02-11" } })).toContain("price-disagrees");
  expect(ids({ price_series: { state: "CURRENT", bars: [], price_basis: "x", last_price_matches_chart_close: true } })).toContain("no-bars");
  expect(ids({ risk: { status: "UNAVAILABLE" } })).toContain("no-risk");
  expect(ids({ candidate_score: { status: "INVALID_EVIDENCE" } })).toContain("shadow-rejected");
  expect(ids({ evidence_state: { messages: ["artifact missing"] } })).toContain("artifact-0");
});


test("a factor that is not VALID is called a default stand-in, never neutral, and the 0-versus-50 distinction is stated", () => {
  for (const [state, countedAs] of [["STALE", "NEUTRAL_FALLBACK"], ["MISSING", "NEUTRAL_FALLBACK"], ["INSUFFICIENT_HISTORY", "NEUTRAL_FALLBACK"], ["ERROR", "NEUTRAL_FALLBACK"]]) {
    const text = legacyStateText(state, countedAs);
    expect(text, state).toContain("default stand-in"); expect(text, state).not.toMatch(/neutral/i); expect(text).toContain(state.toLowerCase());
  }
  expect(legacyStateText("VALID", "OBSERVED")).toBe("Valid · observed");
  expect(legacyStateText("ABSENT", "ABSENT")).toBe("Not exported");
  expect(STAND_IN_NOTE).toMatch(/50/); expect(STAND_IN_NOTE).toMatch(/\b0\b/); expect(STAND_IN_NOTE).toMatch(/lowers the score/); expect(STAND_IN_NOTE).not.toMatch(/neutral/i);
});

test("the evidence view takes every stand-in wording from the tested helper and says 'neutral' nowhere in user-visible text", () => {
  const source = readFileSync(join(__dirname, "../../components/v2/EvidenceView.tsx"), "utf8");
  expect(source).toContain("legacyStateText(line.legacy.state, line.legacy.counted_as)");
  expect(source).toContain("{STAND_IN_NOTE}");
  expect(source.replace(/NEUTRAL_FALLBACK|neutral_fallback_weight/g, "")).not.toMatch(/neutral/i);
});
