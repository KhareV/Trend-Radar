import { test, expect } from "@playwright/test";
import { mkdtemp, mkdir, writeFile, symlink, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { CACHE_KEY, RIGHTS_KEY, type ApiEnvelope, type Page, type ServingItem } from "../../lib/v2/contracts";
import { createResolver } from "../../lib/v2/resolver";
import { applyLeaderboardParams } from "../../lib/v2/semantics";
import { privateSnapshotTransport } from "../../lib/v2/snapshotServer";
import { loadSnapshot } from "../../lib/v2/snapshot";
import { canonical, envelope, page, sha256 } from "../../lib/v2/validation";

const row = (id: string, changes: Partial<ServingItem> = {}): ServingItem => ({ listing_id: id, ticker: id, rights_mode: "SYNTHETIC_ONLY", composite_score: 70, ...changes });
const env = (items: ServingItem[], changes: Partial<ApiEnvelope<Page>> = {}): ApiEnvelope<Page> => ({
  schema_version: "P05_V1", scan_run_id: "fixture-run", universe_revision_id: "fixture-universe",
  as_of_session_date: "2026-10-30", published_at: "2026-10-30T12:00:00Z", method_version: "legacy_v1",
  provider_vintages: {}, manifest_sha256: "a".repeat(64), rights_mode: "SYNTHETIC_ONLY", source: "LIVE",
  quality: { expected_count: items.length, accounted_count: items.length, eligible_count: items.length },
  data: { items, total_count: items.length, limit: 1000, next_cursor: null, order: "desc" }, ...changes,
});
function storage() {
  const values = new Map<string, string>();
  return { values, getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value); }, removeItem: (key: string) => { values.delete(key); } };
}
const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const fetcher = (body: unknown, status = 200) => (async () => response(body, status)) as typeof fetch;

test("array semantics: false excludes null; nulls last; ties use stable listing ID", () => {
  const rows = [row("C", { composite_score: null, trend_template_pass: null }), row("B", { trend_template_pass: false }), row("A", { trend_template_pass: true }), row("D", { composite_score: 0, trend_template_pass: false })];
  expect(applyLeaderboardParams(rows).map(row => row.listing_id)).toEqual(["A", "B", "D", "C"]);
  expect(applyLeaderboardParams(rows, { order: "asc" }).map(row => row.listing_id)).toEqual(["D", "A", "B", "C"]);
  expect(applyLeaderboardParams(rows, { trend_template: false }).map(row => row.listing_id)).toEqual(["B", "D"]);
  expect(applyLeaderboardParams([row("A", { vcp_detected: false }), row("B", { vcp_detected: null })], { vcp: false }).map(row => row.listing_id)).toEqual(["A"]);
  expect(rows.map(row => row.listing_id)).toEqual(["C", "B", "A", "D"]);
});
for (const size of [0, 100, 500, 504, 600]) test(`complete population ${size} caches fully; default display stays 100`, async () => {
  const rows = Array.from({ length: size }, (_, i) => row(String(i).padStart(4, "0")));
  const store = storage();
  const live = await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(env(rows)) }).resolveLeaderboard();
  expect(live.mode).toBe("LIVE");
  expect(live.generation?.envelope.data.items).toHaveLength(size);
  expect(applyLeaderboardParams(rows)).toHaveLength(Math.min(100, size));
  const cached = await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, 500) }).resolveLeaderboard();
  expect(cached.mode).toBe("STALE_CACHE");
  expect(cached.generation?.envelope.data.items).toHaveLength(size);
});

test("full acquisition joins only identical pinned page metadata", async () => {
  const first = env([row("A")]);
  first.data = { ...first.data, total_count: 2, next_cursor: "next" };
  first.quality = { expected_count: 2, accounted_count: 2, eligible_count: 2 };
  const second = { ...first, data: { ...first.data, items: [row("B")], next_cursor: null } };
  let calls = 0;
  const store = storage();
  const run = () => createResolver({ fixtureMode: true, storage: store, fetcher: (async () => response(++calls === 1 ? first : second)) as typeof fetch }).resolveLeaderboard();
  expect((await run()).generation?.envelope.data.items).toHaveLength(2);
  store.values.clear(); calls = 0; second.manifest_sha256 = "b".repeat(64);
  expect((await run()).mode).toBe("NO_DATA");
  expect(store.values.size).toBe(0);
});

test("limited, partial and interrupted results never populate the complete cache", async () => {
  const limited = env([row("A")]); limited.data.total_count = 504; limited.quality = { expected_count: 504, accounted_count: 504, eligible_count: 504 };
  const store = storage();
  expect((await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(limited) }).resolveLeaderboard()).mode).toBe("PARTIAL");
  expect(store.values.size).toBe(0);
  limited.quality.accounted_count = 503;
  limited.quality.eligible_count = 503; limited.data.total_count = 503;
  expect((await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(limited) }).resolveLeaderboard()).mode).toBe("PARTIAL");
  const truncated = (async () => new Response('{"schema_version":')) as typeof fetch;
  expect((await createResolver({ fixtureMode: true, storage: store, fetcher: truncated }).resolveLeaderboard()).mode).toBe("NO_DATA");
});

test("cache schema/corruption is rejected, invalidated and never reclassified live", async () => {
  const store = storage();
  await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(env([row("A")])) }).resolveLeaderboard();
  const cached = JSON.parse(store.values.get(CACHE_KEY)!);
  cached.payload = cached.payload.replace('"composite_score":70', '"composite_score":99');
  store.values.set(CACHE_KEY, JSON.stringify(cached));
  expect((await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, 500) }).resolveLeaderboard()).mode).toBe("NO_DATA");
  expect(store.values.size).toBe(0);
  store.setItem(CACHE_KEY, JSON.stringify({ schema_version: "OLD", payload: "{}", sha256: await sha256("{}") }));
  expect((await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, 500) }).resolveLeaderboard()).mode).toBe("NO_DATA");
});

test("403 and RIGHTS_BLOCKED revoke fallback; 429/500 use verified cache; recovery returns LIVE", async () => {
  const store = storage();
  const good = env([row("A")]);
  const online = () => createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(good) }).resolveLeaderboard();
  await online();
  for (const status of [429, 500]) expect((await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, status) }).resolveLeaderboard()).mode).toBe("STALE_CACHE");
  expect((await online()).mode).toBe("LIVE");
  expect((await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, 403) }).resolveLeaderboard()).mode).toBe("RIGHTS_BLOCKED");
  expect(store.values.has(CACHE_KEY)).toBe(false);
  expect((await createResolver({ fixtureMode: true, fetcher: fetcher({ detail: { code: "RIGHTS_BLOCKED" } }, 503) }).resolveLeaderboard()).mode).toBe("RIGHTS_BLOCKED");
});

test("late market rights revocation cannot be cleared by an older live leaderboard read", async () => {
  const store = storage();
  let release!: (value: Response) => void;
  const held = new Promise<Response>(resolve => { release = resolve; });
  const resolver = createResolver({ fixtureMode: true, storage: store, fetcher: (async () => held) as typeof fetch });
  const pending = resolver.resolveLeaderboard();
  resolver.revokeRights();
  release(response(env([row("A")])));
  expect((await pending).mode).toBe("RIGHTS_BLOCKED");
  expect(store.values.has(CACHE_KEY)).toBe(false);
  expect(store.values.has(RIGHTS_KEY)).toBe(true);
  const recovered = createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(env([row("A")])) });
  expect((await recovered.resolveLeaderboard()).mode).toBe("LIVE");
});

test("a second resolver's denial invalidates an earlier live read and its cache", async () => {
  const store = storage();
  let release!: (value: Response) => void;
  const held = new Promise<Response>(resolve => { release = resolve; });
  const first = createResolver({ fixtureMode: true, storage: store, fetcher: (async () => held) as typeof fetch });
  const second = createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, 403) });
  const pending = first.resolveLeaderboard();
  expect((await second.resolveLeaderboard()).mode).toBe("RIGHTS_BLOCKED");
  release(response(env([row("A")])));
  expect((await pending).mode).toBe("RIGHTS_BLOCKED");
  expect(store.values.has(CACHE_KEY)).toBe(false);
  expect(store.values.has(RIGHTS_KEY)).toBe(true);
});

test("market revocation during cache hashing cannot restore restricted bytes", async () => {
  const store = storage();
  const original = Object.getOwnPropertyDescriptor(globalThis, "crypto")!;
  const digest = globalThis.crypto.subtle.digest.bind(globalThis.crypto.subtle);
  let entered!: () => void, release!: () => void;
  const hashing = new Promise<void>(resolve => { entered = resolve; });
  const held = new Promise<void>(resolve => { release = resolve; });
  Object.defineProperty(globalThis, "crypto", { configurable: true, value: { subtle: { digest: async (...args: Parameters<typeof digest>) => { entered(); await held; return digest(...args); } } } });
  try {
    const resolver = createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(env([row("A")])) });
    const pending = resolver.resolveLeaderboard();
    await hashing;
    resolver.revokeRights();
    release();
    expect((await pending).mode).toBe("RIGHTS_BLOCKED");
    expect(store.values.has(CACHE_KEY)).toBe(false);
    expect(store.values.has(RIGHTS_KEY)).toBe(true);
  } finally {
    release();
    Object.defineProperty(globalThis, "crypto", original);
  }
});

test("market revocation during cached fallback verification cannot return stale listings", async () => {
  const store = storage();
  const resolver = createResolver({ fixtureMode: true, storage: store, fetcher: (async () => response(env([row("A")]), 200)) as typeof fetch });
  expect((await resolver.resolveLeaderboard()).mode).toBe("LIVE");
  const original = Object.getOwnPropertyDescriptor(globalThis, "crypto")!;
  const digest = globalThis.crypto.subtle.digest.bind(globalThis.crypto.subtle);
  let entered!: () => void, release!: () => void;
  const hashing = new Promise<void>(resolve => { entered = resolve; });
  const held = new Promise<void>(resolve => { release = resolve; });
  Object.defineProperty(globalThis, "crypto", { configurable: true, value: { subtle: { digest: async (...args: Parameters<typeof digest>) => { entered(); await held; return digest(...args); } } } });
  try {
    const staleResolver = createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, 500) });
    const pending = staleResolver.resolveLeaderboard();
    await hashing;
    staleResolver.revokeRights();
    release();
    const result = await pending;
    expect(result.mode).toBe("RIGHTS_BLOCKED");
    expect(result.generation).toBeNull();
    expect(store.values.has(CACHE_KEY)).toBe(false);
  } finally {
    release();
    Object.defineProperty(globalThis, "crypto", original);
  }
});

test("fixture gate performs no fetch and preserves v1 cache namespace", async () => {
  const store = storage(); store.setItem("trendradar.cache.v1.leaderboard", "legacy");
  let called = false;
  const result = await createResolver({ fixtureMode: false, storage: store, fetcher: (async () => { called = true; throw new Error(); }) as typeof fetch }).resolveLeaderboard();
  expect(result.mode).toBe("RIGHTS_BLOCKED"); expect(called).toBe(false);
  expect(store.getItem("trendradar.cache.v1.leaderboard")).toBe("legacy");
});

test("unknown/naive clocks and schema mismatch rejected; stale weekend keeps original dates", async () => {
  for (const changes of [{ published_at: "2026-10-30T12:00:00" }, { published_at: "unknown" }, { schema_version: "OLD" }, { as_of_session_date: "2026-02-30" }]) {
    expect(() => envelope({ ...env([]), ...changes }, page)).toThrow();
  }
  const store = storage(); const old = env([]); old.published_at = "2026-01-02T12:00:00Z"; old.as_of_session_date = "2026-01-02";
  await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(old) }).resolveLeaderboard();
  const result = await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, 500) }).resolveLeaderboard();
  expect(result.mode).toBe("STALE_CACHE"); expect(result.as_of).toBe("2026-01-02");
  expect(result.generation?.envelope.published_at).toBe(old.published_at);
});

test("stock requests pin scan_run_id and reject mixed-generation evidence", async () => {
  let url = "";
  const first = await createResolver({ fixtureMode: true, fetcher: fetcher(env([row("A")])) }).resolveLeaderboard();
  const stock = { ...env([]), quality: first.generation!.envelope.quality, data: row("A"), scan_run_id: "other" };
  const resolver = createResolver({ fixtureMode: true, fetcher: (async input => { url = String(input); return response(stock); }) as typeof fetch });
  expect((await resolver.resolveStock(first.generation!, "A")).mode).toBe("NO_DATA");
  expect(url).toContain("scan_run_id=fixture-run");
  expect(url).toContain(`manifest_sha256=${"a".repeat(64)}`);
});

test("stock rights denial revokes the whole cached generation and prevents later offline fallback", async () => {
  const store = storage(); let mode = "live";
  const resolver = createResolver({ fixtureMode: true, storage: store, fetcher: (async () => mode === "live" ? response(env([row("A")])) : mode === "rights" ? response({ detail: { code: "RIGHTS_BLOCKED" } }, 403) : response({}, 500)) as typeof fetch });
  const live = await resolver.resolveLeaderboard(); expect(store.values.has(CACHE_KEY)).toBe(true);
  mode = "rights";
  expect((await resolver.resolveStock(live.generation!, "A")).mode).toBe("RIGHTS_BLOCKED");
  const nextSession = createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, 500), snapshot: (await snapshotFixture()).read });
  expect((await nextSession.resolveLeaderboard()).mode).toBe("RIGHTS_BLOCKED");
  expect(store.getItem(RIGHTS_KEY)).not.toBeNull();
  expect(store.values.has(CACHE_KEY)).toBe(false);
  mode = "offline";
  expect((await resolver.resolveLeaderboard()).mode).toBe("RIGHTS_BLOCKED");
  expect((await resolver.resolveStock(live.generation!, "A")).mode).toBe("RIGHTS_BLOCKED");
  mode = "live";
  expect((await resolver.resolveLeaderboard()).mode).toBe("LIVE");
  expect(store.getItem(RIGHTS_KEY)).toBeNull();
});

test("external rights tombstone during a pinned stock read blocks its result", async () => {
  const store = storage();
  const value = env([row("A")]);
  const live = await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(value) }).resolveLeaderboard();
  let release!: (value: Response) => void;
  const held = new Promise<Response>(resolve => { release = resolve; });
  const resolver = createResolver({ fixtureMode: true, storage: store, fetcher: (async () => held) as typeof fetch });
  const pending = resolver.resolveStock(live.generation!, "A");
  store.setItem(RIGHTS_KEY, JSON.stringify({ schema_version: "P05_RIGHTS_REVOCATION_V1", token: "other-context-denial" }));
  store.removeItem(CACHE_KEY);
  release(response({ ...value, data: row("A") }));
  expect((await pending).mode).toBe("RIGHTS_BLOCKED");
  expect(live.generation!.stocks.A).toBeUndefined();
  expect(store.values.has(CACHE_KEY)).toBe(false);
});

test("verified stock opened online remains available offline from the same checksummed generation", async () => {
  const store = storage(); let online = true;
  const value = env([row("A")]);
  const resolver = createResolver({ fixtureMode: true, storage: store, fetcher: (async input => !online ? response({}, 500) : String(input).includes("/stocks/") ? response({ ...value, data: row("A") }) : response(value)) as typeof fetch });
  const live = await resolver.resolveLeaderboard();
  expect((await resolver.resolveStock(live.generation!, "A")).mode).toBe("LIVE");
  online = false;
  expect((await resolver.resolveStock(live.generation!, "A")).mode).toBe("STALE_CACHE");
  const nextSession = createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, 500) });
  const cached = await nextSession.resolveLeaderboard();
  expect((await nextSession.resolveStock(cached.generation!, "A")).stock?.listing_id).toBe("A");
});

test("private/raw response fields and malformed charts cannot enter the cache", async () => {
  for (const field of ["provider_raw", "private_ai_context"]) {
    const store = storage();
    const malicious = { ...row("A"), [field]: "restricted" };
    const result = await createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(env([malicious])) }).resolveLeaderboard();
    expect(result.mode).toBe("NO_DATA"); expect(store.values.size).toBe(0);
    expect(() => envelope({ ...env([]), [field]: "restricted" }, page)).toThrow(/Undeclared/);
  }
  for (const chart of [
    [{ session_date: "2026-02-30", close: 1 }],
    [{ session_date: "2026-10-31", close: 1 }],
    [{ session_date: "2026-01-02", close: Number.POSITIVE_INFINITY }],
    [{ session_date: "2026-01-02", close: 1 }, { session_date: "2026-01-02", close: 2 }],
    [{ session_date: "2026-01-02", provider_raw: "private" }],
  ]) expect(() => envelope(env([{ ...row("A"), chart }]), page)).toThrow();
  for (const limit of [0, -1, 1001]) expect(() => applyLeaderboardParams([row("A")], { limit })).toThrow(/limit/);
});

async function snapshotFixture() {
  const stock = row("A"); const path = `stocks/${await sha256("A")}.json`;
  const files: Record<string, string> = { "fixture-run/leaderboard.json": JSON.stringify([stock]), [`fixture-run/${path}`]: JSON.stringify(stock) };
  const metadata = env([stock]);
  const manifest = { schema_version: "P05_SNAPSHOT_V1", scan_run_id: metadata.scan_run_id, universe_revision_id: metadata.universe_revision_id,
    as_of_session_date: metadata.as_of_session_date, published_at: metadata.published_at, method_version: metadata.method_version,
    provider_vintages: {}, manifest_sha256: metadata.manifest_sha256, rights_mode: "SYNTHETIC_ONLY", expected_count: 1, accounted_count: 1, eligible_count: 1,
    fields: Object.fromEntries(Object.keys(stock).map(key => [key, "SYNTHETIC_ONLY"])),
    files: await Promise.all(Object.entries(files).map(async ([file, raw]) => ({ path: file.replace("fixture-run/", ""), ...(file.includes("stocks/") ? { listing_id: "A" } : {}), sha256: await sha256(raw), size: new TextEncoder().encode(raw).byteLength }))) };
  files["fixture-run/manifest.json"] = canonical(manifest);
  files["active.json"] = JSON.stringify({ schema_version: "P05_SNAPSHOT_POINTER_V1", scan_run_id: "fixture-run", manifest_sha256: await sha256(files["fixture-run/manifest.json"]) });
  return { files, path, read: async (path: string) => { if (!(path in files)) throw new Error("Missing file"); return files[path]; } };
}

test("snapshot verifies all checksums/field rights; partial stocks and schema mismatch fail closed", async () => {
  const fixture = await snapshotFixture();
  const result = await createResolver({ fixtureMode: true, fetcher: fetcher({}, 500), snapshot: fixture.read }).resolveLeaderboard();
  expect(result.mode).toBe("STATIC_SNAPSHOT"); expect(result.manifest_verified).toBe(true);
  expect((await createResolver({ fixtureMode: true, fetcher: fetcher({}, 500) }).resolveStock(result.generation!, "A")).stock?.listing_id).toBe("A");
  fixture.files[`fixture-run/${fixture.path}`] += " ";
  await expect(loadSnapshot(fixture.read)).rejects.toThrow(/checksum/);
  delete fixture.files[`fixture-run/${fixture.path}`];
  await expect(loadSnapshot(fixture.read)).rejects.toThrow(/Missing/);
  fixture.files["active.json"] = '{"schema_version":"OLD"}';
  await expect(loadSnapshot(fixture.read)).rejects.toThrow(/version/);
});

test("valid snapshot checksums cannot conceal contradictory stock values", async () => {
  const fixture = await snapshotFixture();
  const stockPath = `fixture-run/${fixture.path}`;
  fixture.files[stockPath] = JSON.stringify(row("A", { composite_score: 99 }));
  const manifest = JSON.parse(fixture.files["fixture-run/manifest.json"]);
  const file = manifest.files.find((file: { path: string }) => file.path === fixture.path);
  file.sha256 = await sha256(fixture.files[stockPath]); file.size = new TextEncoder().encode(fixture.files[stockPath]).byteLength;
  fixture.files["fixture-run/manifest.json"] = canonical(manifest);
  fixture.files["active.json"] = JSON.stringify({ schema_version: "P05_SNAPSHOT_POINTER_V1", scan_run_id: "fixture-run", manifest_sha256: await sha256(fixture.files["fixture-run/manifest.json"]) });
  await expect(loadSnapshot(fixture.read)).rejects.toThrow(/Contradictory/);
});

test("hung snapshots, inaccessible paths and network/CORS failures stay unavailable", async () => {
  await expect(loadSnapshot(() => new Promise(() => {}), 10)).rejects.toThrow(/timeout/);
  const networkFailure = (async () => { throw new TypeError("Failed to fetch"); }) as typeof fetch;
  const result = await createResolver({ fixtureMode: true, fetcher: networkFailure, snapshot: async () => { throw new Error("Inaccessible snapshot"); } }).resolveLeaderboard();
  expect(result.mode).toBe("NO_DATA");
  expect(result.quality_reasons).toContain("Inaccessible snapshot");
});

test("server-only private snapshot load works and rejects symlink/path escape", async () => {
  const root = await mkdtemp(join(tmpdir(), "tr-p05-"));
  try {
    const fixture = await snapshotFixture();
    await mkdir(join(root, "fixture-run", "stocks"), { recursive: true });
    for (const [path, raw] of Object.entries(fixture.files)) await writeFile(join(root, path), raw);
    expect((await loadSnapshot(privateSnapshotTransport(root))).envelope.data.items).toHaveLength(1);
    await expect(privateSnapshotTransport(root)("../outside")).rejects.toThrow();
    await symlink(tmpdir(), join(root, "outside"));
    await expect(privateSnapshotTransport(root)("outside")).rejects.toThrow(/outside private root/);
  } finally { await rm(root, { recursive: true, force: true }); }
});

test("backend-built snapshot and SQLite ordering match the actual TypeScript client", async () => {
  const root = await mkdtemp(join(tmpdir(), "tr-p05-cross-"));
  try {
    const result = execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_backend_fixture.py", root], {
      encoding: "utf8", env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" },
    });
    const oracle = JSON.parse(result) as { items: ServingItem[]; queries: { params: import("../../lib/v2/contracts").LeaderboardParams; expected: string[] }[] };
    for (const query of oracle.queries) expect(applyLeaderboardParams(oracle.items, query.params).map(row => row.listing_id)).toEqual(query.expected);
    const generation = await loadSnapshot(privateSnapshotTransport(join(root, "snapshot")));
    expect(generation.envelope.data.items).toHaveLength(104);
    expect(Object.keys(generation.stocks)).toHaveLength(104);
    console.log(`P05 104-listing backend snapshot payload: ${new TextEncoder().encode(canonical(generation)).byteLength} bytes; browser cache budget: 2000000 bytes`);
  } finally { await rm(root, { recursive: true, force: true }); }
});

test("a denial recorded by another tab blocks local use and clears the cache without rewriting the marker", async () => {
  const store = storage();
  const live = createResolver({ fixtureMode: true, storage: store, fetcher: fetcher(env([row("A")])) });
  expect((await live.resolveLeaderboard()).mode).toBe("LIVE");
  expect(store.values.has(CACHE_KEY)).toBe(true);
  // Simulate the other tab's marker, then this tab's storage-event handler.
  store.values.set(RIGHTS_KEY, "other-tab-token");
  live.acknowledgeRevocation();
  expect(store.values.has(CACHE_KEY)).toBe(false);
  expect(store.values.get(RIGHTS_KEY)).toBe("other-tab-token"); // not rewritten: no cross-tab ping-pong
  const offline = createResolver({ fixtureMode: true, storage: store, fetcher: fetcher({}, 500) });
  expect((await offline.resolveLeaderboard()).mode).toBe("RIGHTS_BLOCKED");
  expect((await live.resolveLeaderboard()).generation).not.toBeNull(); // a successful live validation recovers this resolver only after the marker clears
});
