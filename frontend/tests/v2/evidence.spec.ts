import { expect, test } from "@playwright/test";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { CACHE_KEY, RIGHTS_KEY, type CompleteGeneration } from "../../lib/v2/contracts";
import { EVIDENCE_CACHE_KEY, comparisonNotices, contributionCheck, noticeSuffix, parseComparisonEnvelope, parseEvidenceEnvelope, qualityNotices, uncodedNotes } from "../../lib/v2/evidence";
import { createResolver } from "../../lib/v2/resolver";
import { canonical, complete, sha256 } from "../../lib/v2/validation";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
let fx: Json;
let root = "";
test.beforeAll(async () => {
  root = await mkdtemp(join(tmpdir(), "tr-p09-fixture-"));
  execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_evidence_fixture.py", root], { encoding: "utf8", env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
  fx = JSON.parse(await readFile(join(root, "p09.json"), "utf8"));
});
test.afterAll(async () => { if (root) await rm(root, { recursive: true, force: true }); });

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
function storage() {
  const values = new Map<string, string>();
  return { values, getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value); }, removeItem: (key: string) => { values.delete(key); } };
}
async function live(store = storage(), routes: (url: URL) => Response | Promise<Response> = () => response({}, 500), online = true) {
  const fetcher = (async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "http://x");
    if (url.pathname.endsWith("/serving/leaderboard")) return online ? response(fx.leaderboard) : response({}, 500);
    return routes(url);
  }) as typeof fetch;
  const resolver = createResolver({ fixtureMode: true, storage: store, fetcher });
  const result = await resolver.resolveLeaderboard();
  return { resolver, store, generation: result.generation as CompleteGeneration, result };
}

test("real backend evidence, shadow, transition and comparison envelopes parse and agree with themselves", () => {
  for (const id of Object.keys(fx.evidence)) {
    const parsed = parseEvidenceEnvelope(fx.evidence[id]);
    expect(parsed.data.identity.listing_id).toBe(id);
    expect(parsed.data.factors).toHaveLength(10);
    expect(parsed.data.context_tabs.every(tab => tab.state === "NOT_CONNECTED")).toBe(true);
    expect(parsed.data.candidate_score.published).toBe(false);
  }
  const reproducing = parseEvidenceEnvelope(fx.evidence["NSE:EEE"]).data;
  expect(reproducing.legacy_score.reproduces_published).toBe(true);
  expect(contributionCheck(reproducing).ok).toBe(true);
  expect(contributionCheck(parseEvidenceEnvelope(fx.evidence["NSE:AAA"]).data).ok).toBe(true);      // arithmetic is internally consistent...
  expect(parseEvidenceEnvelope(fx.evidence["NSE:AAA"]).data.legacy_score.reproduces_published).toBe(false);   // ...even though the overridden published value does not reproduce
  const moves = parseEvidenceEnvelope(fx.evidence_with_prior).data.transitions;
  expect(moves.state).toBe("AVAILABLE"); expect(moves.baseline?.scan_run_id).toBe(fx.earlier.scan_run_id);
  for (const key of ["compare2", "compare5", "compare_mixed"]) expect(parseComparisonEnvelope(fx[key]).data.rows.length).toBeGreaterThan(10);
  expect(parseComparisonEnvelope(fx.compare5).data.listings).toHaveLength(5);
});

test("the displayed total recomputes from the displayed rows and flags a stale or altered contribution", () => {
  const data = parseEvidenceEnvelope(fx.evidence["NSE:EEE"]).data;
  const sum = data.factors.reduce((total, line) => total + line.legacy.contribution!, 0);
  expect(Math.abs(sum - data.legacy_score.recomputed_total!)).toBeLessThan(0.0051);       // only the 4-decimal rounding residual separates them
  const altered = clone(data); altered.factors[0].legacy.contribution! += 1;
  expect(contributionCheck(altered).ok).toBe(false);
  const absent = clone(data); absent.factors[2].legacy.contribution = null;
  expect(contributionCheck(absent).ok).toBe(false);
});

test("tampered, contradictory or widened responses are rejected", () => {
  const mutations: Array<[string, (v: Json) => void]> = [
    ["undeclared top-level field", v => { v.data.extra = 1; }],
    ["unsupported evidence version", v => { v.data.evidence_version = "P09_V2"; }],
    ["published candidate score", v => { v.data.candidate_score.published = true; }],
    ["non-finite metric", v => { v.data.risk.metrics[0].value = "NaN"; }],
    ["available metric without a value", v => { const m = v.data.risk.metrics.find((x: Json) => x.status === "AVAILABLE"); m.value = null; }],
    ["unavailable metric carrying a value", v => { const m = v.data.risk.metrics.find((x: Json) => x.status === "AVAILABLE"); m.status = "UNAVAILABLE"; m.reason = "X"; }],
    ["unavailable metric without a reason", v => { const m = v.data.risk.metrics.find((x: Json) => x.status === "AVAILABLE"); m.status = "UNAVAILABLE"; m.value = null; m.reason = null; }],
    ["unknown factor state", v => { v.data.factors[0].legacy.state = "FINE"; }],
    ["context tab claiming to be connected", v => { v.data.context_tabs[0].state = "CONNECTED"; }],
    ["non-increasing price sessions", v => { v.data.price_series.bars[5].session_date = v.data.price_series.bars[1].session_date; }],
    ["nested object in metric detail", v => { v.data.risk.metrics[0].detail = { a: { b: { c: { d: { e: 1 } } } } }; }],
    ["rights mode widened", v => { v.rights_mode = "PUBLIC"; }],
  ];
  for (const [name, mutate] of mutations) { const bad = clone(fx.evidence["NSE:AAA"]); mutate(bad); expect(() => parseEvidenceEnvelope(bad), name).toThrow(); }
  const compareMutations: Array<[string, (v: Json) => void]> = [
    ["series length differs from dates", v => { v.data.series.values["NSE:AAA"].pop(); }],
    ["series for an undeclared listing", v => { v.data.series.values["NSE:ZZZ"] = v.data.series.dates.map(() => 100); }],
    ["cell value without an available status", v => { v.data.rows.find((row: Json) => row.metric_id === "period_return").values["NSE:AAA"].status = "UNAVAILABLE"; }],
    ["unavailable cell without a reason", v => { const cell = v.data.rows.find((row: Json) => row.metric_id === "period_return").values["NSE:AAA"]; cell.status = "UNAVAILABLE"; cell.value = null; cell.reason = null; }],
    ["aligned period contradicting its series", v => { v.data.aligned_period.sessions = 7; }],
    ["benchmark of the wrong length", v => { v.data.series.benchmark_values.pop(); }],
  ];
  for (const [name, mutate] of compareMutations) { const bad = clone(fx.compare2); mutate(bad); expect(() => parseComparisonEnvelope(bad), name).toThrow(); }
});

test("live evidence is pinned, cached with a checksum and served as stale only when verified", async () => {
  let calls = 0;
  const { resolver, store, generation } = await live(storage(), url => { calls++; return url.pathname.includes("/stocks/") ? response(fx.evidence["NSE:EEE"]) : response({}, 404); });
  const result = await resolver.resolveEvidence(generation, "NSE:EEE");
  expect(result.mode).toBe("LIVE"); expect(calls).toBe(1);
  expect(store.values.has(EVIDENCE_CACHE_KEY)).toBe(true);
  const offline = await (await live(store, () => response({}, 500))).resolver.resolveEvidence(generation, "NSE:EEE");
  expect(offline.mode).toBe("STALE_CACHE"); expect(offline.evidence?.data.identity.listing_id).toBe("NSE:EEE");
  const other = await (await live(store, () => response({}, 500))).resolver.resolveEvidence(generation, "NSE:AAA");
  expect(other.mode).toBe("NO_DATA"); expect(other.evidence).toBeNull();                      // a different listing is never served from another entry
  store.values.set(EVIDENCE_CACHE_KEY, store.values.get(EVIDENCE_CACHE_KEY)!.replace("NSE:EEE", "NSE:EEX"));
  expect((await (await live(store, () => response({}, 500))).resolver.resolveEvidence(generation, "NSE:EEE")).mode).toBe("NO_DATA");   // checksum mismatch discards the cache
  expect(store.values.has(EVIDENCE_CACHE_KEY)).toBe(false);
});

test("evidence from another generation, another listing or a contradicted headline is never accepted", async () => {
  const { resolver, generation } = await live();
  const otherRun = clone(fx.evidence["NSE:EEE"]); otherRun.scan_run_id = "another-run";
  const otherListing = clone(fx.evidence["NSE:AAA"]);                                                  // AAA payload served for EEE
  const contradicted = clone(fx.evidence["NSE:EEE"]); contradicted.data.legacy_score.published_composite = 1;
  const futureBars = clone(fx.evidence["NSE:EEE"]); futureBars.data.price_series.bars.push({ session_date: "2999-01-01", open: 1, high: 1, low: 1, close: 1, volume: 1 });
  for (const [name, body] of [["mixed scan id", otherRun], ["wrong listing", otherListing], ["contradicted score", contradicted], ["future bar", futureBars]] as const) {
    const isolated = await live(storage(), () => response(body));
    const result = await isolated.resolver.resolveEvidence(isolated.generation, "NSE:EEE");
    expect(result.mode, name).toBe("NO_DATA"); expect(result.evidence, name).toBeNull();
  }
  expect((await resolver.resolveEvidence(generation, "NSE:NOPE")).mode).toBe("NO_DATA");
});

test("a rights denial revokes evidence and comparison caches and blocks later offline use", async () => {
  const store = storage();
  const first = await live(store, url => url.pathname.includes("/compare") ? response(fx.compare2) : response(fx.evidence["NSE:EEE"]));
  expect((await first.resolver.resolveEvidence(first.generation, "NSE:EEE")).mode).toBe("LIVE");
  expect((await first.resolver.resolveComparison(first.generation, ["NSE:AAA", "NSE:BBB"], 126)).mode).toBe("LIVE");
  expect(store.values.has(EVIDENCE_CACHE_KEY)).toBe(true);
  const denied = await live(store, () => response({ detail: { schema_version: "P05_V1", code: "RIGHTS_BLOCKED" } }, 403));
  expect((await denied.resolver.resolveEvidence(first.generation, "NSE:EEE")).mode).toBe("RIGHTS_BLOCKED");
  expect(store.values.has(EVIDENCE_CACHE_KEY)).toBe(false); expect(store.values.has(CACHE_KEY)).toBe(false); expect(store.values.has(RIGHTS_KEY)).toBe(true);
  const after = await live(store, () => response({}, 500), false);      // backend unreachable: the recorded denial still wins over any cache
  expect(after.result.mode).toBe("RIGHTS_BLOCKED");
  expect((await after.resolver.resolveEvidence(first.generation, "NSE:EEE")).mode).toBe("RIGHTS_BLOCKED");
  expect((await after.resolver.resolveComparison(first.generation, ["NSE:AAA", "NSE:BBB"], 126)).mode).toBe("RIGHTS_BLOCKED");
});

test("a denial that lands while evidence is in flight wins over the late success", async () => {
  const store = storage();
  let release!: () => void; const hold = new Promise<void>(resolve => { release = resolve; });
  const { resolver, generation } = await live(store, async () => { await hold; return response(fx.evidence["NSE:EEE"]); });
  const pending = resolver.resolveEvidence(generation, "NSE:EEE");
  resolver.revokeRights(); release();
  const result = await pending;
  expect(result.mode).toBe("RIGHTS_BLOCKED"); expect(result.evidence).toBeNull(); expect(store.values.has(EVIDENCE_CACHE_KEY)).toBe(false);
});

test("comparison requests are pinned and a response for different listings, window or run is rejected", async () => {
  const seen: URL[] = [];
  const { resolver, generation } = await live(storage(), url => { seen.push(url); return response(url.searchParams.get("listing_ids") === "NSE:AAA,NSE:BBB" ? fx.compare2 : fx.compare5); });
  const two = await resolver.resolveComparison(generation, ["NSE:AAA", "NSE:BBB"], 126);
  expect(two.mode).toBe("LIVE");
  expect(seen[0].searchParams.get("scan_run_id")).toBe(generation.envelope.scan_run_id);
  expect(seen[0].searchParams.get("manifest_sha256")).toBe(generation.envelope.manifest_sha256);
  expect(seen[0].searchParams.get("sessions")).toBe("126");
  const five = await resolver.resolveComparison(generation, ["NSE:AAA", "NSE:BBB", "NSE:CCC", "NSE:DDD", "NSE:EEE"], 126);
  expect(five.mode).toBe("LIVE"); expect(five.comparison!.data.listings).toHaveLength(5);
  expect((await resolver.resolveComparison(generation, ["NSE:AAA", "NSE:CCC"], 126)).mode).toBe("NO_DATA");   // server answered a different set
  expect((await resolver.resolveComparison(generation, ["NSE:AAA", "NSE:BBB"], 63)).mode).toBe("NO_DATA");   // the server echoed 126 sessions for a 63-session request
  const mixed = clone(fx.compare2); mixed.manifest_sha256 = "f".repeat(64);
  const bad = await live(storage(), () => response(mixed));
  expect((await bad.resolver.resolveComparison(bad.generation, ["NSE:AAA", "NSE:BBB"], 126)).mode).toBe("NO_DATA");
});

test("the complete generation validator still accepts the backend leaderboard unchanged (P05 compatibility)", () => {
  const generation = complete({ envelope: fx.leaderboard, stocks: {}, source_fetched_at: new Date().toISOString(), manifest_verified: true });
  expect(generation.envelope.data.items).toHaveLength(5);
});

test("reserved identifiers are refused and parsed maps cannot reach Object.prototype", () => {
  for (const key of ["__proto__", "constructor", "prototype"]) {
    const series = clone(fx.compare2); Object.defineProperty(series.data.series.values, key, { value: series.data.series.dates.map(() => 100), enumerable: true });
    expect(() => parseComparisonEnvelope(JSON.parse(JSON.stringify(series))), key).toThrow();
    const raw = JSON.stringify(fx.compare2).replace('"NSE:AAA":{"value"', `"${key}":{"value"`);
    expect(() => parseComparisonEnvelope(JSON.parse(raw)), `cells ${key}`).toThrow();
  }
  const safe = parseComparisonEnvelope(fx.compare2).data;
  expect(Object.getPrototypeOf(safe.series.values)).toBeNull();
  expect(Object.getPrototypeOf(safe.rows[0].values)).toBeNull();
  expect((safe.series.values as Record<string, unknown>)["toString"]).toBeUndefined();
  expect((safe.rows[0].values as Record<string, unknown>)["constructor"]).toBeUndefined();
});

async function seededCache(store: ReturnType<typeof storage>, key: string, envelope: unknown) {
  const payload = canonical([{ key, envelope }]);
  store.values.set(EVIDENCE_CACHE_KEY, JSON.stringify({ schema_version: "P09_CACHE_V1", payload, sha256: await sha256(payload) }));
}

test("a checksummed but inconsistent cache entry is held to the same checks as live data", async () => {
  const { resolver, store, generation } = await live(storage(), () => response({}, 500));
  const pin = generation.envelope;
  const key = `E|${pin.scan_run_id}|${pin.manifest_sha256}|NSE:EEE`;
  const mutations: Array<[string, (v: Json) => void]> = [
    ["wrong ticker", v => { v.data.identity.ticker = "ZZZ"; }],
    ["contradicted published composite", v => { v.data.legacy_score.published_composite = 1; }],
    ["bar after the session", v => { v.data.price_series.bars.push({ session_date: "2999-01-01", open: 1, high: 1, low: 1, close: 1, volume: 1 }); }],
    ["different session", v => { v.data.price_series.as_of_session_date = "2000-01-03"; }],
  ];
  for (const [name, mutate] of mutations) {
    const poisoned = clone(fx.evidence["NSE:EEE"]); mutate(poisoned);
    await seededCache(store, key, poisoned);
    const result = await resolver.resolveEvidence(generation, "NSE:EEE");
    expect(result.mode, name).toBe("NO_DATA"); expect(result.evidence, name).toBeNull();
  }
  await seededCache(store, key, fx.evidence["NSE:EEE"]);
  expect((await resolver.resolveEvidence(generation, "NSE:EEE")).mode).toBe("STALE_CACHE");        // control: the genuine entry is still served
});

test("a checksummed but inconsistent comparison cache entry is rejected", async () => {
  const { resolver, store, generation } = await live(storage(), () => response({}, 500));
  const pin = generation.envelope, ids = ["NSE:AAA", "NSE:BBB"];
  const key = `C|${pin.scan_run_id}|${pin.manifest_sha256}|${ids.join(",")}|126`;
  const earlier = clone(fx.compare2);                      // ends one session early: drop the last aligned date everywhere
  earlier.data.series.dates.pop(); for (const id of Object.keys(earlier.data.series.values)) earlier.data.series.values[id].pop(); earlier.data.series.benchmark_values.pop();
  earlier.data.aligned_period.sessions -= 1; earlier.data.aligned_period.end = earlier.data.series.dates.at(-1);
  const wrongTicker = clone(fx.compare2); wrongTicker.data.listings[0].ticker = "ZZZ";
  const wrongWindow = clone(fx.compare2); wrongWindow.data.aligned_period.sessions_requested = 63;
  for (const [name, body] of [["ends before the session", earlier], ["ticker differs from the pinned row", wrongTicker], ["window differs", wrongWindow]] as const) {
    await seededCache(store, key, body);
    const result = await resolver.resolveComparison(generation, ids, 126);
    expect(result.mode, name).toBe("NO_DATA"); expect(result.comparison, name).toBeNull();
  }
  await seededCache(store, key, fx.compare2);
  expect((await resolver.resolveComparison(generation, ids, 126)).mode).toBe("STALE_CACHE");
});

test("comparison-status fields are required and may not contradict their reason", () => {
  for (const [name, mutate] of [
    ["missing factor_comparison", (v: Json) => { delete v.data.transitions.factor_comparison; }],
    ["unavailable without a reason", (v: Json) => { v.data.transitions.rule_comparison = { status: "UNAVAILABLE", reason: null }; }],
    ["available with a reason", (v: Json) => { v.data.transitions.factor_comparison = { status: "AVAILABLE", reason: "METHOD_CHANGED" }; }],
    ["unknown status", (v: Json) => { v.data.transitions.factor_comparison = { status: "MAYBE", reason: null }; }],
  ] as const) { const bad = clone(fx.evidence_with_prior); mutate(bad); expect(() => parseEvidenceEnvelope(bad), name).toThrow(); }
  const changed = parseEvidenceEnvelope(fx.evidence_method_changed).data.transitions;
  expect(changed.method_changed).toBe(true);
  expect(changed.factor_comparison).toEqual({ status: "UNAVAILABLE", reason: "METHOD_CHANGED" });
});

test("the notice lists the page renders are exactly what the ribbon summarises", () => {
  const clean = parseEvidenceEnvelope(fx.evidence["NSE:EEE"]).data;
  expect(qualityNotices(clean)).toEqual([]); expect(noticeSuffix(qualityNotices(clean))).toBe("");
  const mismatch = parseEvidenceEnvelope(fx.evidence["NSE:AAA"]).data;                          // overridden composite does not reproduce
  expect(qualityNotices(mismatch).map(n => n.id)).toEqual(["score-mismatch"]);
  expect(noticeSuffix(qualityNotices(mismatch))).toBe(" · 1 data-quality notice: score evidence mismatch");
  const changed = parseEvidenceEnvelope(fx.evidence_method_changed).data;
  expect(qualityNotices(changed).map(n => n.id)).toContain("method-changed");
  const everything = clone(parseEvidenceEnvelope(fx.evidence["NSE:EEE"]).data);
  everything.price_series.state = "STALE"; everything.price_series.last_bar_date = "2025-02-19"; everything.price_series.last_price_matches_chart_close = false; everything.price_series.price_basis = null;
  everything.evidence_state.messages = ["note"]; everything.factors[0].legacy.contribution! += 1;
  expect(qualityNotices(everything).map(n => n.id).sort()).toEqual(["artifact-0", "basis", "contributions", "price-disagrees", "stale-chart"]);
  const five = parseComparisonEnvelope(fx.compare5).data;
  expect(comparisonNotices(five).map(n => n.id)).toEqual(["sectors"]);
  expect(comparisonNotices(parseComparisonEnvelope(fx.compare2).data)).toEqual([]);
  const coded = clone(parseComparisonEnvelope(fx.compare2).data); coded.notes.push("SERIES_WITHHELD_IMPOSSIBLE_GAP: AAA (an adjacent close ratio above 5x is not a return).");
  expect(comparisonNotices(coded).map(n => n.short)).toEqual(["series withheld impossible gap"]);
  expect(uncodedNotes(coded).some(note => note.startsWith("SERIES_WITHHELD"))).toBe(false);          // a coded note is shown once, as a notice
});

test("comparison coverage invariants: partial lists both sides, a different method cannot claim a completed comparison", () => {
  const partial = clone(fx.evidence_with_prior);
  partial.data.transitions.rule_comparison = { status: "PARTIAL", reason: "RULE_EVIDENCE_UNKNOWN_FOR_SOME", compared_ids: ["a"], skipped_ids: ["b"] };
  expect(parseEvidenceEnvelope(partial).data.transitions.rule_comparison.status).toBe("PARTIAL");
  expect(qualityNotices(parseEvidenceEnvelope(partial).data).map(n => n.id)).toContain("partial-rules");
  for (const [name, mutate] of [
    ["partial without skipped ids", (v: Json) => { v.data.transitions.rule_comparison = { status: "PARTIAL", reason: "X", compared_ids: ["a"], skipped_ids: [] }; }],
    ["partial without compared ids", (v: Json) => { v.data.transitions.rule_comparison = { status: "PARTIAL", reason: "X", compared_ids: [], skipped_ids: ["b"] }; }],
    ["available that lists skipped rules", (v: Json) => { v.data.transitions.rule_comparison = { status: "AVAILABLE", reason: null, compared_ids: ["a"], skipped_ids: ["b"] }; }],
    ["partial without a reason", (v: Json) => { v.data.transitions.rule_comparison = { status: "PARTIAL", reason: null, compared_ids: ["a"], skipped_ids: ["b"] }; }],
  ] as const) { const bad = clone(fx.evidence_with_prior); mutate(bad); expect(() => parseEvidenceEnvelope(bad), name).toThrow(); }
  // a method change (or an unusable baseline) that claims a completed factor or rule comparison would print a false "no change"
  const lying = clone(fx.evidence_method_changed); lying.data.transitions.factor_comparison = { status: "AVAILABLE", reason: null };
  expect(() => parseEvidenceEnvelope(lying)).toThrow();
  const lyingBaseline = clone(fx.evidence["NSE:EEE"]);
  lyingBaseline.data.transitions = { ...lyingBaseline.data.transitions, state: "UNAVAILABLE", reason: "NO_PRIOR_GENERATION", baseline: null, rule_comparison: { status: "AVAILABLE", reason: null } };
  expect(() => parseEvidenceEnvelope(lyingBaseline)).toThrow();
});
