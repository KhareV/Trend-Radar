import { expect, test } from "@playwright/test";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { groupDigits, parseEvents, parseFacts, parseHistory } from "../../lib/v2/knowledge";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
let fx: Json;
let root = "";
test.beforeAll(async () => {
  root = await mkdtemp(join(tmpdir(), "tr-p11-fixture-"));
  execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_knowledge_fixture.py", root], { encoding: "utf8", env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
  fx = JSON.parse(await readFile(join(root, "p11.json"), "utf8"));
});
test.afterAll(async () => { if (root) await rm(root, { recursive: true, force: true }); });
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));

test("real backend facts, history and events parse, and state honestly what they are", () => {
  const facts = parseFacts(fx.facts);
  const byKey = Object.fromEntries(facts.facts.map(f => [`${f.concept}:${f.period_end}`, f]));
  expect(byKey["revenue:2026-09-30"].value_reported).toBe("1240");              // the restated figure is the latest known
  expect(byKey["revenue:2026-09-30"].revision_no).toBe(2);
  expect(byKey["ebitda:2026-09-30"]).toMatchObject({ value_state: "REPORTED", value_reported: "0", value_base: "0" });          // a reported zero
  expect(byKey["ebitda:2025-09-30"]).toMatchObject({ value_state: "NOT_REPORTED", value_reported: null, value_base: null });     // is not a zero
  expect(byKey["net_profit_attributable:2026-09-30"].value_reported).toBe("-12.25");
  expect(byKey["revenue:2025-09-30"].audit_status).toBe("NOT_STATED");                                          // a comparative column makes no audit claim
  expect(byKey["revenue:2026-09-30"].audit_status).toBe("UNAUDITED");
  expect(parseEvents(fx.events).cluster_total).toBe(6);
  expect(parseEvents(fx.events).issuer_event_counts).toEqual({ iss_a: 5, iss_b: 1 });
  const early = parseFacts(fx.facts_early);
  expect(early.facts.find(f => f.concept === "revenue" && f.period_end === "2026-09-30")).toMatchObject({ value_reported: "1250.5", revision_no: 1 });
  const history = parseHistory(fx.history);
  expect(history.revisions.map(r => [r.revision_no, r.value_reported])).toEqual([[1, "1250.5"], [2, "1240"]]);
  const events = parseEvents(fx.events);
  const dividend = events.events.filter(e => e.event_type === "CAPITAL_ALLOCATION" && e.issuer_ids.includes("iss_a"));
  expect(dividend).toHaveLength(2);
  expect(dividend.every(e => e.cluster.size === 2 && e.cluster.contested)).toBe(true);
  expect(new Set(dividend.map(e => e.cluster.cluster_id)).size).toBe(1);
  expect(dividend.find(e => e.source_authority === 1)!.claims[0].verification_state).toBe("CONTESTED");
  expect(dividend.find(e => e.source_authority === 3)!.claims[0].verification_state).toBe("CONFIRMED_FILING_FACT");
  const merger = events.events.find(e => e.event_type === "MERGER_ACQUISITION")!;
  expect(merger.issuer_ids).toEqual(["iss_a", "iss_b"]);
  expect(events.events.some(e => e.entities.some(l => l.status === "AMBIGUOUS"))).toBe(true);
  expect(parseEvents(fx.events_early).events.every(e => !e.cluster.contested)).toBe(true);                                       // the later contradicting report did not exist yet
  expect(parseFacts(fx.facts_excerpt_revoked).facts).toEqual([]);
  expect(parseEvents(fx.events_excerpt_revoked).events.every(e => e.claims.length === 0)).toBe(true);
});

test("a contradictory or unrecognised facts or events response is refused, never rendered", () => {
  const factCases: Array<[string, (v: Json) => void]> = [
    ["a value on a not-reported fact", v => { const f = v.facts.find((x: Json) => x.value_state === "NOT_REPORTED"); f.value_reported = "0"; f.value_base = "0"; }],
    ["a reported fact without a value", v => { const f = v.facts.find((x: Json) => x.value_state === "REPORTED"); f.value_base = null; }],
    ["a float amount", v => { v.facts[0].value_reported = 1250.5; }],
    ["a scientific-notation amount", v => { v.facts[0].value_reported = "1e3"; }],
    ["a revision chain that contradicts its number", v => { v.facts.find((x: Json) => x.revision_no === 2).supersedes_revision_id = null; }],
    ["derived without inputs", v => { v.facts[0].derivation = "DERIVED"; }],
    ["a period that contradicts its type", v => { v.facts[0].period_type = "POINT"; }],
    ["a revision known only after the requested time", v => { v.as_known_at = "2000-01-01T00:00:00.000000+00:00"; }],
    ["two revisions of one fact in one answer", v => { v.facts[1] = { ...v.facts[0], revision_id: "rev_other" }; }],
    ["a body field", v => { v.facts[0].body = "<script>"; }],
    ["a live rights mode", v => { v.rights_mode = "LIVE"; }],
    ["an unknown scope", v => { v.facts[0].consolidation = "GROUP"; }],
    ["an unknown scale", v => { v.facts[0].scale = "BANANAS"; }],
    ["a false converted value", v => { v.facts[0].value_base = "999"; }],
    ["evidence with a bad digest", v => { v.facts[0].evidence.span_digest = "xyz"; }],
    ["evidence with an empty span", v => { v.facts[0].evidence.span_end = v.facts[0].evidence.span_start; }],
    ["an over-long passage", v => { v.facts[0].evidence.passage = "x".repeat(701); }],
    ["published long after it was first known", v => { v.facts[0].filing_published_at = "2999-01-01T00:00:00.000000+00:00"; }],
    ["more facts than the total", v => { v.total = 1; }],
    ["a missing field", v => { delete v.withheld; }],
    ["a missing withdrawn_at", v => { delete v.facts[0].withdrawn_at; }],
    ["an unknown audit status", v => { v.facts[0].audit_status = "PROBABLY_AUDITED"; }],
  ];
  for (const [name, mutate] of factCases) { const bad = clone(fx.facts); mutate(bad); expect(() => parseFacts(bad), name).toThrow(); }
  const eventCases: Array<[string, (v: Json) => void]> = [
    ["a news report confirming a filing fact", v => { const e = v.events.find((x: Json) => x.source_authority === 1); e.claims[0].verification_state = "CONFIRMED_FILING_FACT"; }],
    ["a contradicted claim shown as an inference", v => { const e = v.events.find((x: Json) => x.source_authority === 1); e.claims[0].verification_state = "INFERENCE"; }],
    ["a contradicted claim in an uncontested cluster", v => { const e = v.events.find((x: Json) => x.source_authority === 1); e.cluster.contested = false; }],
    ["a surprise claim", v => { v.events[0].claims[0].relation = "EARNINGS_SURPRISE_PERCENT"; }],
    ["a resolved entity without an issuer", v => { const e = v.events.find((x: Json) => x.entities.some((l: Json) => l.status === "RESOLVED")); e.entities.find((l: Json) => l.status === "RESOLVED").issuer_id = null; }],
    ["an ambiguous link that names an instrument", v => { const e = v.events.find((x: Json) => x.entities.some((l: Json) => l.status === "AMBIGUOUS")); e.entities.find((l: Json) => l.status === "AMBIGUOUS").instrument_ids = ["ins_x"]; }],
    ["an ambiguous clock that is point-in-time eligible", v => { v.events[0].time_state = "AMBIGUOUS"; v.events[0].pit_eligible = true; }],
    ["an event not yet available at the stated time", v => { v.as_of = "2000-01-01T00:00:00.000000+00:00"; }],
    ["an empty cluster", v => { v.events[0].cluster.size = 0; }],
    ["a resolved entity missing from the issuers", v => { const e = v.events.find((x: Json) => x.issuer_ids.length); e.issuer_ids = []; }],
    ["a duplicate event", v => { v.events[1] = v.events[0]; }],
    ["an unknown status", v => { v.events[0].status = "GONE"; }],
    ["more clusters than events", v => { v.cluster_total = v.total + 1; }],
    ["no clusters for some events", v => { v.cluster_total = 0; }],
    ["a missing cluster count", v => { delete v.cluster_total; }],
    ["a negative issuer count", v => { v.issuer_event_counts.iss_a = -1; }],
  ];
  for (const [name, mutate] of eventCases) { const bad = clone(fx.events); mutate(bad); expect(() => parseEvents(bad), name).toThrow(); }
  const badHistory = clone(fx.history); badHistory.revisions.reverse();
  expect(() => parseHistory(badHistory)).toThrow();
  const futureHistory = clone(fx.history); futureHistory.as_known_at = "2000-01-01T00:00:00+00:00";
  expect(() => parseHistory(futureHistory)).toThrow();
  for (const parse of [parseFacts, parseEvents, parseHistory]) { expect(() => parse(null)).toThrow(); expect(() => parse([])).toThrow(); }
});

test("amounts are grouped from their decimal text, never through a float", () => {
  expect(groupDigits("12505000000")).toBe("12,505,000,000");
  expect(groupDigits("-12.25")).toBe("−12.25");
  expect(groupDigits("1250.5")).toBe("1,250.5");
  expect(groupDigits("0")).toBe("0");
  expect(groupDigits("123456789012345678901234567890.123456789")).toBe("123,456,789,012,345,678,901,234,567,890.123456789");        // beyond double precision, exact
  expect(groupDigits("-0.001")).toBe("−0.001");
});

test("format characters that disguise text are removed from facts and claims", () => {
  const bad = clone(fx.facts);
  bad.facts[0].raw_label = "Revenue‮ from operations";
  bad.facts[0].evidence.passage = "pass⁦age";
  expect(parseFacts(bad).facts[0].raw_label).toBe("Revenue from operations");
  expect(parseFacts(bad).facts[0].evidence.passage).toBe("passage");
});
