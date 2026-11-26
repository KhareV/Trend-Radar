import { expect, test } from "@playwright/test";
import { LEGACY_KEY, LOCAL_KEY, MonitorStore } from "../../lib/monitor/store";
import { emptyState, ops, parseState } from "../../lib/monitor/state";
import { LIMITS, type StorageLike, type Thesis } from "../../lib/monitor/types";

class Fake implements StorageLike {
  data = new Map<string, string>();
  quota = false;
  afterSet: ((key: string, value: string) => void) | null = null;
  get length() { return this.data.size; }
  key(i: number) { return [...this.data.keys()][i] ?? null; }
  getItem(k: string) { return this.data.get(k) ?? null; }
  setItem(k: string, v: string) {
    if (this.quota) { const e = new Error("full"); e.name = "QuotaExceededError"; throw e; }
    this.data.set(k, v);
    this.afterSet?.(k, v);
  }
  removeItem(k: string) { this.data.delete(k); }
}
let tick = 0;
const clock = () => `2026-11-01T12:${String(Math.floor(tick / 60) % 60).padStart(2, "0")}:${String(tick++ % 60).padStart(2, "0")}.000Z`;
const make = (fake: Fake) => new MonitorStore(fake, clock);
const list = (s: MonitorStore) => s.getSnapshot().state.lists[s.getSnapshot().state.default_list];
const stored = (f: Fake) => { const p = parseState(f.getItem(LOCAL_KEY)!); if (!("state" in p)) throw new Error("stored state invalid"); return p.state; };

test("a fresh browser gets one default list, a private workspace key and a mirrored legacy key", () => {
  const f = new Fake(), s = make(f);
  expect(s.getSnapshot().status).toBe("EMPTY");
  expect(list(s).name).toBe("Watchlist");
  expect(s.getSnapshot().state.workspace_key).toMatch(/^[a-f0-9]{48}$/);
  expect(f.getItem(LEGACY_KEY)).toBe("[]");
  expect(s.mutate(ops.addEntry(list(s).id, { ticker: "TCS", listing_id: "NSE:TCS" })).ok).toBe(true);
  expect(JSON.parse(f.getItem(LEGACY_KEY)!)).toEqual(["TCS"]);                                              // the previous build still reads the default list
});

test("the pre-P14 ticker array migrates once, verbatim-backed-up, as UNRESOLVED entries", () => {
  const f = new Fake();
  f.setItem(LEGACY_KEY, JSON.stringify(["RELIANCE", "TCS", "TCS", 7, "", null, "INFY"]));
  const s = make(f);
  expect(s.getSnapshot().status).toBe("MIGRATED");
  expect(list(s).entries.map(e => [e.ticker, e.identity, e.listing_id])).toEqual([["RELIANCE", "UNRESOLVED", null], ["TCS", "UNRESOLVED", null], ["INFY", "UNRESOLVED", null]]);
  const backups = [...f.data.keys()].filter(k => k.includes(".backup."));
  expect(backups).toHaveLength(1);
  expect(f.getItem(backups[0])).toBe(JSON.stringify(["RELIANCE", "TCS", "TCS", 7, "", null, "INFY"]));         // the original bytes, untouched
  const again = make(f);                                                                                       // a second load must not migrate or back up again
  expect(again.getSnapshot().status).toBe("OK");
  expect([...f.data.keys()].filter(k => k.includes(".backup."))).toHaveLength(1);
});

test("tickers resolve to listings only when exactly one published row matches", () => {
  const f = new Fake();
  f.setItem(LEGACY_KEY, JSON.stringify(["AAA", "TWIN", "GONE"]));
  const s = make(f);
  const rows = [{ listing_id: "NSE:AAA", ticker: "AAA" }, { listing_id: "NSE:TWIN", ticker: "TWIN" }, { listing_id: "BSE:TWIN", ticker: "TWIN" }];
  s.mutate(ops.resolveEntries(list(s).id, rows));
  const by = Object.fromEntries(list(s).entries.map(e => [e.ticker, e]));
  expect(by.AAA).toMatchObject({ identity: "RESOLVED", listing_id: "NSE:AAA" });
  expect(by.TWIN).toMatchObject({ identity: "UNRESOLVED", listing_id: null });                                  // ambiguous: never guessed
  expect(by.GONE.identity).toBe("UNRESOLVED");
});

test("corrupt or structurally invalid data is moved aside, reported and recoverable; it is never silently dropped", () => {
  for (const bad of ["{not json", JSON.stringify({ schema_version: "P14_LOCAL_V1", rev: 1 }), JSON.stringify({ ...emptyState("2026-11-01T00:00:00Z"), extra: 1 })]) {
    const f = new Fake();
    f.setItem(LOCAL_KEY, bad);
    const s = make(f);
    expect(s.getSnapshot().status).toBe("RECOVERED_FROM_CORRUPTION");
    const backups = s.getSnapshot().backups;
    expect(backups).toHaveLength(1);
    expect(f.getItem(backups[0])).toBe(bad);
    expect(list(s).entries).toEqual([]);
  }
  const f = new Fake(), good = emptyState("2026-11-01T00:00:00Z");
  good.lists[good.default_list].entries.push({ listing_id: "NSE:AAA", ticker: "AAA", identity: "RESOLVED", issuer_id: null, added_at: "2026-11-01T00:00:00Z" });
  f.setItem(LOCAL_KEY, JSON.stringify(good).replace('"rev":1', '"rev":0'));                                    // invalid rev
  const s = make(f);
  expect(s.getSnapshot().status).toBe("RECOVERED_FROM_CORRUPTION");
  f.setItem(`${LOCAL_KEY}.backup.manual`, JSON.stringify(good));
  expect(s.restoreBackup(`${LOCAL_KEY}.backup.manual`).ok).toBe(true);
  expect(list(s).entries.map(e => e.ticker)).toEqual(["AAA"]);
  expect(s.restoreBackup("somebody.elses.key").ok).toBe(false);
});

test("an identity flag that contradicts the listing id, and oversized lists, are refused on load", () => {
  const base = emptyState("2026-11-01T00:00:00Z");
  const wrong = JSON.parse(JSON.stringify(base));
  wrong.lists[wrong.default_list].entries.push({ listing_id: null, ticker: "X", identity: "RESOLVED", issuer_id: null, added_at: "2026-11-01T00:00:00Z" });
  expect("error" in parseState(JSON.stringify(wrong))).toBe(true);
  const big = JSON.parse(JSON.stringify(base));
  big.lists[big.default_list].entries = Array.from({ length: LIMITS.entries + 1 }, (_, i) => ({ listing_id: `NSE:${i}`, ticker: `T${i}`, identity: "RESOLVED", issuer_id: null, added_at: "2026-11-01T00:00:00Z" }));
  expect("error" in parseState(JSON.stringify(big))).toBe(true);
});

test("data written by a NEWER schema is opened read-only and never overwritten", () => {
  const f = new Fake(), future = JSON.stringify({ schema_version: "P14_LOCAL_V2", anything: true });
  f.setItem(LOCAL_KEY, future);
  const s = make(f);
  expect(s.getSnapshot()).toMatchObject({ status: "INCOMPATIBLE_NEWER_VERSION", readOnly: true });
  expect(s.mutate(ops.createList("x"))).toEqual({ ok: false, error: "READ_ONLY_INCOMPATIBLE" });
  expect(f.getItem(LOCAL_KEY)).toBe(future);
});

test("quota exhaustion keeps the edit in memory, says so, exports it, and persists it when space returns", () => {
  const f = new Fake(), s = make(f);
  f.quota = true;
  const result = s.mutate(ops.addEntry(list(s).id, { ticker: "NEW", listing_id: "NSE:NEW" }));
  expect(result).toEqual({ ok: false, error: "QUOTA_EXCEEDED" });
  expect(s.getSnapshot()).toMatchObject({ unsaved: true, error: "QUOTA_EXCEEDED" });
  expect(list(s).entries.map(e => e.ticker)).toEqual(["NEW"]);                                                // not lost
  expect(JSON.parse(s.exportJson()).lists[s.getSnapshot().state.default_list].entries).toHaveLength(1);       // and recoverable by the user
  expect(f.getItem(LOCAL_KEY)).not.toContain("NEW");                                                          // honestly not stored
  f.quota = false;
  expect(s.mutate(ops.addEntry(list(s).id, { ticker: "TWO", listing_id: "NSE:TWO" })).ok).toBe(true);
  expect(stored(f).lists[stored(f).default_list].entries.map(e => e.ticker)).toEqual(["NEW", "TWO"]);          // the earlier unsaved edit was kept
  expect(s.getSnapshot()).toMatchObject({ unsaved: false, error: null });
});

test("quota pressure frees only this app's old backups, never user data", () => {
  const f = new Fake();
  for (let i = 0; i < 3; i += 1) f.setItem(`${LOCAL_KEY}.backup.2026-01-0${i + 1}.corrupt`, "old");
  f.setItem("someone.elses.key", "precious");
  const s = make(f);
  let calls = 0;
  const realSet = f.setItem.bind(f);
  f.setItem = (k: string, v: string) => { if (k === LOCAL_KEY && calls++ === 0) { const e = new Error("full"); e.name = "QuotaExceededError"; throw e; } realSet(k, v); };
  expect(s.mutate(ops.createList("Second")).ok).toBe(true);
  expect(f.getItem("someone.elses.key")).toBe("precious");
  expect([...f.data.keys()].filter(k => k.includes(".backup.")).length).toBeLessThan(3);
});

test("two tabs editing one list both keep their edits, and a lost update is detected and retried", () => {
  const f = new Fake(), a = make(f), b = make(f);
  a.mutate(ops.addEntry(list(a).id, { ticker: "A", listing_id: "NSE:A" }));
  b.mutate(ops.addEntry(list(b).id, { ticker: "B", listing_id: "NSE:B" }));                                   // b never saw a's edit in memory
  expect(stored(f).lists[stored(f).default_list].entries.map(e => e.ticker).sort()).toEqual(["A", "B"]);
  a.load();
  expect(list(a).entries.map(e => e.ticker).sort()).toEqual(["A", "B"]);
  // a competing tab writes immediately after b's write and before b's read-back: b must notice and re-apply on the newer state
  let raced = false;
  f.afterSet = (key) => {
    if (key === LOCAL_KEY && !raced) {
      raced = true;
      const latest = stored(f);
      f.data.set(LOCAL_KEY, JSON.stringify({ ...ops.addEntry(latest.default_list, { ticker: "RACER", listing_id: "NSE:RACER" })(latest, "2026-11-01T12:59:00.000Z"), rev: latest.rev + 1, nonce: "racer" }));
    }
  };
  expect(b.mutate(ops.addEntry(list(b).id, { ticker: "C", listing_id: "NSE:C" })).ok).toBe(true);
  expect(stored(f).lists[stored(f).default_list].entries.map(e => e.ticker).sort()).toEqual(["A", "B", "C", "RACER"]);
});

test("list management: rename, duplicate, tag, delete (with its theses and rules), and the last list cannot be deleted", () => {
  const f = new Fake(), s = make(f), first = list(s).id;
  s.mutate(ops.addEntry(first, { ticker: "A", listing_id: "NSE:A" }));
  s.mutate(ops.renameList(first, "  Core   holdings  "));
  expect(list(s).name).toBe("Core holdings");
  expect(s.mutate(ops.renameList(first, "   ")).ok).toBe(false);
  s.mutate(ops.setTags(first, ["Banks", "banks", "  Large Cap "]));
  expect(list(s).tags).toEqual(["banks", "large-cap"]);
  s.mutate(ops.duplicateList(first, "Copy"));
  const copy = s.getSnapshot().state.order[1];
  expect(s.getSnapshot().state.lists[copy].entries.map(e => e.ticker)).toEqual(["A"]);
  s.mutate(ops.addEntry(copy, { ticker: "Z", listing_id: "NSE:Z" }));
  expect(list(s).entries).toHaveLength(1);                                                                    // the copy is independent
  const thesis: Thesis = { thesis_id: "th_1", list_id: copy, listing_id: "NSE:Z", ticker: "Z", assertions: ["Margins expand"], horizon: "MONTHS_3_12", evidence_refs: [], invalidation_rule_ids: ["r1"],
    source_preference: "OFFICIAL_ONLY", created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z", method: { method_id: "legacy_v1", scan_run_id: "run", captured_at: "2026-11-01T00:00:00Z" }, notes: "private" };
  expect(s.mutate(ops.putThesis(thesis)).ok).toBe(true);
  expect(s.mutate(ops.putRule({ rule_id: "r1", watchlist_id: copy, listing_ids: ["NSE:Z"], condition: { kind: "LEVEL", metric: "composite_score", op: "GTE", level: 50 } })).ok).toBe(true);
  s.mutate(ops.deleteList(copy));
  expect(Object.keys(s.getSnapshot().state.theses)).toEqual([]);
  expect(Object.keys(s.getSnapshot().state.rules)).toEqual([]);
  expect(s.mutate(ops.deleteList(first))).toMatchObject({ ok: false, error: "INVALID", detail: "LAST_LIST" });
});

test("theses are validated, stay out of the evaluator payload, and cannot exceed their limits", () => {
  const f = new Fake(), s = make(f), id = list(s).id;
  const base: Thesis = { thesis_id: "th_1", list_id: id, listing_id: null, ticker: "A", assertions: ["a"], horizon: "WEEKS_1_4", evidence_refs: [{ kind: "ALERT", ref: "alt_1" }], invalidation_rule_ids: [],
    source_preference: "ANY_DISCLOSED", created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z", method: { method_id: null, scan_run_id: null, captured_at: "2026-11-01T00:00:00Z" }, notes: "SECRET NOTE" };
  expect(s.mutate(ops.putThesis(base)).ok).toBe(true);
  for (const bad of [{ ...base, assertions: Array(LIMITS.assertions + 1).fill("x") }, { ...base, assertions: ["x".repeat(LIMITS.assertionChars + 1)] }, { ...base, horizon: "FOREVER" as never },
                     { ...base, notes: "n".repeat(LIMITS.notesChars + 1) }, { ...base, list_id: "missing" }, { ...base, evidence_refs: [{ kind: "TWEET" as never, ref: "x" }] }, { ...base, thesis_id: "bad id" }]) {
    expect(s.mutate(ops.putThesis(bad)).ok, JSON.stringify(bad).slice(0, 60)).toBe(false);
  }
  s.mutate(ops.putRule({ rule_id: "r1", watchlist_id: id, listing_ids: ["NSE:A"], condition: { kind: "LEVEL", metric: "composite_score", op: "GTE", level: 50 } }));
  const wire = JSON.stringify(Object.values(s.getSnapshot().state.rules));
  expect(wire).not.toContain("SECRET NOTE");
  expect(s.mutate(ops.putRule({ rule_id: "r2", watchlist_id: id, listing_ids: ["NSE:A"], condition: { kind: "LEVEL" }, padding: "x".repeat(5000) })).ok).toBe(false);
});

test("import validates, keeps this browser's workspace key, and refuses oversized or malformed files", () => {
  const f = new Fake(), s = make(f), key = s.getSnapshot().state.workspace_key;
  const other = emptyState("2026-11-01T00:00:00Z");
  other.lists[other.default_list].name = "Imported";
  expect(s.importJson(JSON.stringify(other)).ok).toBe(true);
  expect(list(s).name).toBe("Imported");
  expect(s.getSnapshot().state.workspace_key).toBe(key);
  expect(s.importJson("{}").ok).toBe(false);
  expect(s.importJson("x".repeat(1_000_001)).ok).toBe(false);
});

test("without any storage the edit is kept in memory, flagged, and never reported as saved", () => {
  const s = new MonitorStore(null, clock);
  const result = s.mutate(ops.createList("Memory only"));
  expect(result).toEqual({ ok: false, error: "STORAGE_UNAVAILABLE" });
  expect(s.getSnapshot()).toMatchObject({ unsaved: true, error: "STORAGE_UNAVAILABLE" });
  expect(Object.values(s.getSnapshot().state.lists).map(l => l.name)).toContain("Memory only");
});

test("erasing local data removes the state and this app's backups only", () => {
  const f = new Fake();
  f.setItem(LEGACY_KEY, '["A"]');
  f.setItem("other", "keep");
  const s = make(f);
  s.eraseLocal();
  expect([...f.data.keys()].filter(k => k.includes(".backup."))).toEqual([]);
  expect(f.getItem("other")).toBe("keep");
  expect(list(s).entries).toEqual([]);
});

test("a stock starred by the previous build after the upgrade is adopted as unresolved; a removal there never deletes anything here", () => {
  const f = new Fake(), s = make(f);
  s.mutate(ops.addEntry(list(s).id, { ticker: "KEEP", listing_id: "NSE:KEEP" }));
  f.setItem(LEGACY_KEY, JSON.stringify(["OLDBUILD"]));                                                         // the older build wrote its own list (KEEP is missing from it)
  s.load();
  expect(list(s).entries.map(e => [e.ticker, e.identity])).toEqual([["KEEP", "RESOLVED"], ["OLDBUILD", "UNRESOLVED"]]);
  expect(JSON.parse(f.getItem(LEGACY_KEY)!)).toEqual(["KEEP", "OLDBUILD"]);                                    // and the mirror is rewritten from the merged list
});

test("reserved object keys are refused as identifiers so a hostile backup cannot reach the prototype", () => {
  const bad = JSON.parse(JSON.stringify(emptyState("2026-11-01T00:00:00Z")));
  bad.lists["__proto__"] = { ...bad.lists[bad.default_list], id: "__proto__" }; bad.order.push("__proto__");
  expect("error" in parseState(JSON.stringify(bad).replace('"__proto__":', '"__proto__":'))).toBe(true);
  const raw = `{"schema_version":"P14_LOCAL_V1","rev":1,"nonce":"n","updated_at":"2026-11-01T00:00:00Z","workspace_key":"${"a1b2".repeat(12)}","lists":{"__proto__":{"id":"__proto__","name":"EVIL","tags":[],"entries":[],"created_at":"2026-11-01T00:00:00Z","updated_at":"2026-11-01T00:00:00Z"}},"order":["__proto__"],"default_list":"__proto__","theses":{},"rules":{},"settings":{"evaluator_consent":true,"last_visit":null,"last_evaluated_at":null}}`;
  expect("error" in parseState(raw)).toBe(true);
  expect(({} as Record<string, unknown>).name).toBeUndefined();
});
