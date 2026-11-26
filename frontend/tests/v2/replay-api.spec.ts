import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ReplayApiError, call, json, parseCapabilities, parseReplay, parseVerify } from "../../lib/replay/api";

const root = mkdtempSync(join(tmpdir(), "tr-p15-unit-"));
execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_replay_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: "pipe" });
const fx = JSON.parse(readFileSync(join(root, "p15.json"), "utf8"));
test.afterAll(() => rmSync(root, { recursive: true, force: true }));
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));

test("real backend replay responses parse, and every verdict keeps its meaning", () => {
  const caps = parseCapabilities(fx.capabilities);
  expect(caps.state).toBe("ACTIVE");
  expect(caps.coverage.universes).toEqual(["U_FIXTURE"]);
  expect(caps.coverage.sessions?.count).toBe(420);
  expect(caps.claims).toEqual({ survivorship_bias_free: false, empirically_validated: false, forecasting_validated: false });
  const r = parseReplay(fx.replay_recompute);
  expect(r.validity).toBe("SYNTHETIC_FIXTURE_ONLY");
  expect(r.records.length).toBe(8);
  expect(r.records.some(x => x.factors.rs_raw.state === "INSUFFICIENT_HISTORY" && x.factors.rs_raw.value === null)).toBe(true);
  expect((r.outcome as { label: string }).label).toBe("REALIZED_AFTER_DECISION");
  expect(parseReplay(fx.replay_saved).saved).not.toBeNull();
  for (const key of ["replay_unreproducible", "replay_rights_blocked", "replay_corrupt", "replay_saved_missing"]) {
    const x = parseReplay(fx[key]);
    expect(["UNREPRODUCIBLE", "RIGHTS_BLOCKED", "ARCHIVE_CORRUPT"]).toContain(x.validity);
    expect(x.records).toEqual([]);
  }
  expect(parseReplay(fx.replay_licensed_valid).validity).toBe("VALID_PIT_REPLAY");
  expect(parseReplay(fx.replay_licensed_valid).empirical_use).toBe("PERMITTED_BY_RIGHTS_NOT_VALIDATED");
  expect(parseVerify(fx.verify_ok).ok).toBe(true);
  expect(parseVerify(fx.verify_corrupt).ok).toBe(false);
});

test("the contract is closed: undeclared fields, unsupported claims and contradictions are discarded", () => {
  const base = fx.replay_recompute;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const bad = (mutate: (v: any) => void) => { const v = clone(base); mutate(v); expect(() => parseReplay(v)).toThrow(); };
  bad(v => { v.extra = 1; });
  bad(v => { v.claims.survivorship_bias_free = true; });
  bad(v => { v.claims.empirically_validated = true; });
  bad(v => { v.claims.forecasting_validated = true; });
  bad(v => { v.schema_version = "P15_REPLAY_V9"; });
  bad(v => { v.validity = "VALIDATED"; });
  bad(v => { v.records[0].factors.rs_raw.state = "INSUFFICIENT_HISTORY"; v.records[0].factors.rs_raw.value = 0.5; });       // a number beside a non-valid state
  bad(v => { v.records[0].factors.rs_raw.state = "VALID"; v.records[0].factors.rs_raw.value = null; });
  bad(v => { v.records[0].factors.rs_raw.value = "NaN"; });
  bad(v => { v.records[0].unknown = 1; });
  bad(v => { v.universe.listings[0].extra = 1; });
  bad(v => { v.validity = "VALID_PIT_REPLAY"; });                                                                         // empirical use is still BLOCKED
  const blocked = clone(fx.replay_rights_blocked); blocked.records = clone(fx.replay_recompute.records);
  expect(() => parseReplay(blocked)).toThrow();                                                                           // a blocked replay never carries data
  expect(() => parseCapabilities({ ...clone(fx.capabilities), extra: 1 })).toThrow();
  expect(() => parseCapabilities({ ...clone(fx.capabilities), datasets: [{ ...fx.capabilities.datasets[0], dataset_id: "../../x" }] })).toThrow();
});

test("diagnostic blocks are bounded and stripped of control characters", () => {
  expect(json("a‮b​c")).toBe("abc");
  expect(() => json({ a: { b: { c: { d: { e: { f: { g: 1 } } } } } } })).toThrow();
  expect(() => json(Array.from({ length: 2001 }, () => 1))).toThrow();
  expect(() => json(Number.POSITIVE_INFINITY)).toThrow();
  const v = clone(fx.replay_recompute); v.limitations[0] = "x".repeat(601);
  expect(() => parseReplay(v)).toThrow();
});

test("transport failures map to distinct kinds and nothing unvalidated is returned", async () => {
  const original = globalThis.fetch;
  const respond = (status: number, body: unknown) => { globalThis.fetch = (async () => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })) as typeof fetch; };
  try {
    respond(403, { detail: { schema_version: "P15_V1", code: "REPLAY_DISABLED" } });
    await expect(call("/capabilities", parseCapabilities)).rejects.toMatchObject({ kind: "DISABLED", code: "REPLAY_DISABLED" });
    respond(503, { detail: { code: "ARCHIVE_NOT_ACTIVE" } });
    await expect(call("/capabilities", parseCapabilities)).rejects.toMatchObject({ kind: "NOT_ACTIVE" });
    respond(503, { detail: { code: "ARCHIVE_CORRUPT" } });
    await expect(call("/replay", parseReplay)).rejects.toMatchObject({ kind: "UNAVAILABLE" });
    respond(422, { detail: { code: "NAIVE_INSTANT" } });
    await expect(call("/replay", parseReplay)).rejects.toMatchObject({ kind: "REJECTED", code: "NAIVE_INSTANT" });
    respond(404, { detail: { code: "DATASET_NOT_FOUND" } });
    await expect(call("/datasets/x/verify", parseVerify)).rejects.toMatchObject({ kind: "NOT_FOUND" });
    respond(200, { schema_version: "P15_REPLAY_V1", nonsense: true });
    await expect(call("/replay", parseReplay)).rejects.toMatchObject({ kind: "INVALID_RESPONSE" });
    globalThis.fetch = (async () => { throw new TypeError("network down"); }) as typeof fetch;
    await expect(call("/capabilities", parseCapabilities)).rejects.toMatchObject({ kind: "OFFLINE" });
    globalThis.fetch = ((_: unknown, init?: RequestInit) => new Promise((_resolve, reject) => init?.signal?.addEventListener("abort", () => reject(init.signal!.reason)))) as typeof fetch;
    await expect(call("/capabilities", parseCapabilities, { timeoutMs: 20 })).rejects.toMatchObject({ kind: "TIMEOUT" });
    let sent: RequestInit | undefined;
    globalThis.fetch = (async (_: unknown, init?: RequestInit) => { sent = init; return new Response(JSON.stringify(fx.capabilities), { status: 200 }); }) as typeof fetch;
    await call("/capabilities", parseCapabilities);
    expect(sent?.cache).toBe("no-store");
    expect(sent?.method).toBe("GET");
    expect(new ReplayApiError("OFFLINE").kind).toBe("OFFLINE");
  } finally { globalThis.fetch = original; }
});
