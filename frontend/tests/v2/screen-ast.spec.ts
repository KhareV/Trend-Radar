import { expect, test } from "@playwright/test";
import { DEFAULT_SCREEN, SCREEN_FIELDS, evaluateNode, evaluateScreen, validateScreen, type ScreenAST } from "@/lib/v2/screenAst";
import type { CompleteGeneration, ServingItem } from "@/lib/v2/contracts";

const item = (id: string, values: Partial<ServingItem> = {}): ServingItem => ({ listing_id: id, ticker: id, sector: "A", rights_mode: "SYNTHETIC_ONLY", composite_score: 0, last_price: 0, trend_template_pass: false, ...values });
function generation(items: ServingItem[]): CompleteGeneration { return { envelope: { schema_version: "P05_V1", scan_run_id: "p08-fixture", manifest_sha256: "a".repeat(64), universe_revision_id: "p08-universe", as_of_session_date: "2026-10-30", published_at: "2026-10-30T12:00:00Z", method_version: "legacy_v1", provider_vintages: {}, rights_mode: "SYNTHETIC_ONLY", source: "LIVE", quality: { expected_count: items.length, accounted_count: items.length, eligible_count: items.length }, data: { items, total_count: items.length, limit: Math.max(1, items.length), next_cursor: null, order: "desc" } }, stocks: {}, source_fetched_at: "2026-10-30T12:01:00Z", manifest_verified: true }; }
const p = (field: string, op: string, value?: unknown) => ({ kind: "predicate", field, op, ...(value === undefined ? {} : { value }) });
function screen(root: unknown, changes: Record<string, unknown> = {}): ScreenAST { return validateScreen({ ...DEFAULT_SCREEN, root, ...changes }); }

test("strict Kleene logic distinguishes false, zero and unknown through nested NOT/AND/OR", () => {
  const values = { trend_template_pass: null, vcp_detected: false, composite_score: 0 };
  expect(evaluateNode(screen(p("trend_template_pass", "eq", false)).root, values)).toBeNull();
  expect(evaluateNode(screen({ kind: "group", op: "not", children: [p("trend_template_pass", "eq", false)] }).root, values)).toBeNull();
  expect(evaluateNode(screen({ kind: "group", op: "and", children: [p("trend_template_pass", "eq", false), p("vcp_detected", "eq", true)] }).root, values)).toBe(false);
  expect(evaluateNode(screen({ kind: "group", op: "or", children: [p("trend_template_pass", "eq", false), p("vcp_detected", "eq", false)] }).root, values)).toBe(true);
  expect(evaluateNode(screen(p("composite_score", "eq", 0)).root, values)).toBe(true);
  expect(evaluateNode(screen(p("trend_template_pass", "is_missing")).root, values)).toBe(true);
  expect(evaluateNode(screen(p("trend_template_pass", "is_valid")).root, values)).toBe(false);
});

test("AST rejects injection, malformed operators, nonnumeric values and oversized nesting", () => {
  for (const invalid of [p("score; DROP TABLE rows;--", "eq", 1), p("last_price", "gte", "5"), p("last_price", "eq", NaN), p("last_price", "eq", Infinity), p("sector", "gte", "A"), p("last_price", "between", [5, 1]), p("last_price", "is_valid", null), { kind: "group", op: "not", children: [p("ticker", "is_valid"), p("sector", "is_valid")] }]) expect(() => screen(invalid)).toThrow();
  let nested: unknown = p("ticker", "is_valid"); for (let i = 0; i < 8; i++) nested = { kind: "group", op: "not", children: [nested] };
  expect(() => screen(nested)).toThrow(/limit/);
  expect(() => screen(p("last_price", "gte", 1), { columns: ["ticker", "ticker"] })).toThrow();
  expect(() => screen(p("last_price", "gte", 1), { sort: [{ field: "x;DROP", direction: "asc" }] })).toThrow();
  expect(() => screen(p("last_price", "gte", 1), { limit: 10001 })).toThrow();
  expect(() => screen(p("last_price", "gte", 1), { version: "P09_AST_V1" })).toThrow();
  expect(() => screen({ ...p("last_price", "gte", 1), unit: "USD/share" })).toThrow(/unit/);
  expect(() => screen(p("ticker", "eq", "\ud800"))).toThrow(/text/);
  expect(() => screen(p("ticker", "eq", "🙂"))).not.toThrow();
});

for (const size of [0, 500, 601]) test(`complete ${size} listing screen has no hidden display cap`, async () => {
  const rows = Array.from({ length: size }, (_, i) => item(`NSE:${String(i).padStart(3, "0")}`, { composite_score: i % 3 }));
  const data = await evaluateScreen(generation(rows), screen(p("listing_id", "is_valid")));
  expect(data.eligible).toBe(size); expect(data.total).toBe(size); expect(data.items).toHaveLength(size);
  expect(data.excluded).toBe(0); expect(data.unknown).toBe(0);
});

test("rank scopes, ties, null-last ordering and missing rows are deterministic", async () => {
  const rows = [item("Z", { composite_score: null }), item("B", { composite_score: 10 }), item("A", { composite_score: 10 }), item("D", { composite_score: 30, sector: "B" }), item("E", { composite_score: 40, sector: null })];
  const universe = await evaluateScreen(generation(rows), screen(p("listing_id", "is_valid")));
  expect(universe.items.map(row => row.item.listing_id)).toEqual(["E", "D", "A", "B", "Z"]);
  expect(universe.items.find(row => row.item.listing_id === "A")!.values.composite_rank).toBe(3);
  const sector = await evaluateScreen(generation(rows), screen(p("listing_id", "is_valid"), { rank_scope: "SECTOR" }));
  expect(sector.items.find(row => row.item.listing_id === "A")!.values.composite_rank).toBe(1);
  expect(sector.items.find(row => row.item.listing_id === "E")!.values.composite_rank).toBeNull();
  expect(sector.rank_basis).toBe("RAW_P05_SECTOR_LABEL_UNVERIFIED");
});

test("20 observed-bar turnover is INR per observed session and withholds incomplete evidence", async () => {
  const bars = Array.from({ length: 20 }, (_, i) => ({ session_date: `2026-10-${String(i + 11).padStart(2, "0")}`, close: 2, volume: 10 }));
  const rows = [item("A", { chart: bars }), item("B", { chart: bars.slice(1) }), item("C", { chart: [{ ...bars[0], close: 0 }, ...bars.slice(1)] })];
  const data = await evaluateScreen(generation(rows), screen(p("listing_id", "is_valid")));
  expect(data.items.find(row => row.item.listing_id === "A")!.values.avg_turnover_20).toBe(20);
  expect(data.items.find(row => row.item.listing_id === "B")!.values.avg_turnover_20).toBeNull();
  expect(data.items.find(row => row.item.listing_id === "C")!.values.avg_turnover_20).toBeNull(); // zero close is a data fault, not valid evidence
  expect(SCREEN_FIELDS.avg_turnover_20.unit).toBe("INR/observed session");
});

test("fractional return threshold treats 0.05 as five percent, not five whole units", async () => {
  const chart = [{ session_date: "2026-10-29", close: 100, volume: 1 }, { session_date: "2026-10-30", close: 105, volume: 1 }];
  const rows = [item("A", { chart }), item("B", { chart: [{ ...chart[0], close: 0 }, chart[1]] })];
  const fivePercent = await evaluateScreen(generation(rows), screen(p("return_1_fraction", "gte", 0.05)));
  expect(fivePercent.total).toBe(1); expect(fivePercent.unknown).toBe(1);
  expect(fivePercent.items[0].values.return_1_fraction).toBeCloseTo(0.05);
  expect((await evaluateScreen(generation(rows), screen(p("return_1_fraction", "gte", 5)))).total).toBe(0);
  expect(SCREEN_FIELDS.return_1_fraction.unit).toBe("fraction");
  expect(() => screen({ ...p("return_1_fraction", "gte", 0.05), unit: "percent" })).toThrow(/unit/);
});

test("fractional return boundary comparison avoids divide-then-subtract cancellation", async () => {
  for (const [close, op, threshold] of [[105, "eq", 0.05], [105, "lte", 0.05], [115, "gte", 0.15], [115, "eq", 0.15]] as const) {
    const chart = [{ session_date: "2026-10-29", close: 100 }, { session_date: "2026-10-30", close }];
    expect((await evaluateScreen(generation([item("A", { chart })]), screen(p("return_1_fraction", op, threshold)))).total).toBe(1);
  }
});

test("turnover accumulation is bit-identical to the API's left-to-right accumulation", async () => {
  // Python 3.12 sum() would give 12.34; the specified left-to-right result is 12.340000000000007.
  const bars = Array.from({ length: 20 }, (_, i) => ({ session_date: `2026-10-${String(i + 11).padStart(2, "0")}`, close: 12.34, volume: 1 }));
  const data = await evaluateScreen(generation([item("A", { chart: bars })]), screen(p("listing_id", "is_valid")));
  expect(data.items[0].values.avg_turnover_20).toBe(12.340000000000007);
  const realistic = Array.from({ length: 20 }, (_, i) => ({ session_date: `2026-10-${String(i + 11).padStart(2, "0")}`, close: Math.round((100.07 + (i + 1) * 0.13) * 100) / 100, volume: 49_000_000 + i + 1 }));
  let expected = 0; for (const bar of realistic) expected += (bar.close * bar.volume) / 20;
  expect((await evaluateScreen(generation([item("A", { chart: realistic })]), screen(p("listing_id", "is_valid")))).items[0].values.avg_turnover_20).toBe(expected);
});

test("a true decimal five percent move satisfies gte, eq and lte at 0.05 for non-dyadic prices", async () => {
  for (const [previous, current] of [[7, 7.35], [20, 21], [1234.56, 1296.288], [100, 105]]) {
    const chart = [{ session_date: "2026-10-29", close: previous }, { session_date: "2026-10-30", close: current }];
    for (const op of ["gte", "eq", "lte"]) expect((await evaluateScreen(generation([item("A", { chart })]), screen(p("return_1_fraction", op, 0.05)))).total, `${previous}->${current} ${op}`).toBe(1);
  }
});

test("a zero close makes return and turnover missing instead of a valid -100% or zero", async () => {
  const chart = [{ session_date: "2026-10-29", close: 100 }, { session_date: "2026-10-30", close: 0 }];
  const data = await evaluateScreen(generation([item("A", { chart })]), screen(p("return_1_fraction", "is_missing")));
  expect(data.total).toBe(1);
});
