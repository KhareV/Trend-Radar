import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { ensureFixtures } from "../v2-assistant-browser/fixtures";
import * as api from "../../lib/assistant/api";
import { describeError } from "../../lib/assistant/text";
import { ERROR_CODES, FALLBACKS } from "../../lib/assistant/contract";
import { FALLBACK_TEXT, CLAIM_LABEL } from "../../lib/assistant/text";
test.setTimeout(300000);
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;
let fx: Any;
test.beforeAll(() => { fx = JSON.parse(readFileSync(ensureFixtures(), "utf8")); });
interface Call { url: string; init: RequestInit }
function fakeFetch(handler: (c: Call) => Response | Promise<Response>): Call[] {
  const calls: Call[] = [];
  (globalThis as Any).fetch = (url: string, init: RequestInit) => { const c = { url: String(url), init }; calls.push(c); return Promise.resolve(handler(c)); };
  return calls;
}
const json = (body: unknown, status = 200, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });
const kind = async (p: Promise<unknown>) => { try { await p; return "OK"; } catch (e) { return e instanceof api.AssistantApiError ? `${e.kind}:${e.code ?? ""}:${e.status ?? ""}` : `OTHER:${String(e)}`; } };

test("requests are fixed paths on the assistant namespace with no credentials, no cache and a body made only of validated fields", async () => {
  const calls = fakeFetch(c => (c.url.endsWith("/capabilities") ? json(fx.capabilities) : c.url.endsWith("/plan") ? json(fx.investigate_plan) : json(fx.investigate_answer)));
  await api.getCapabilities();
  await api.createPlan(fx.investigate_request);
  await api.runAnswer({ session_id: fx.investigate_plan.session_id, plan_id: fx.investigate_plan.plan_id });
  expect(calls.map(c => `${c.init.method} ${c.url}`)).toEqual(["GET /api/v2/assistant/capabilities", "POST /api/v2/assistant/plan", "POST /api/v2/assistant/answer"]);
  for (const c of calls) { expect(c.init.cache).toBe("no-store"); expect(c.init.credentials).toBe("omit"); expect(c.init.referrerPolicy).toBe("no-referrer"); expect(Object.keys(c.init.headers as object).every(h => ["Accept", "Content-Type"].includes(h))).toBe(true); }
  expect(JSON.parse(calls[2].init.body as string)).toEqual({ session_id: fx.investigate_plan.session_id, plan_id: fx.investigate_plan.plan_id });      // execution is by two opaque ids only
  expect((calls[0].init.headers as Record<string, string>)["Content-Type"]).toBeUndefined();
});
test("an answer request cannot be given a step, a tool, a permission, a right or a workspace key: only two well-formed opaque ids", async () => {
  fakeFetch(() => json(fx.investigate_answer));
  expect(await kind(api.runAnswer({ session_id: "ses_x", plan_id: fx.investigate_plan.plan_id }))).toMatch(/^REJECTED/);
  expect(await kind(api.runAnswer({ session_id: fx.investigate_plan.session_id, plan_id: "'; DROP TABLE x;--" }))).toMatch(/^REJECTED/);
  expect(await kind(api.deleteSession("../../etc/passwd"))).toMatch(/^REJECTED/);
  expect(await kind(api.getCitation(fx.investigate_plan.session_id, "https://evil.example"))).toMatch(/^REJECTED/);
  expect(await kind(api.getCitation("ses_zz", fx.citation_evidence_id))).toMatch(/^REJECTED/);
});
test("HTTP failures map to typed kinds and the backend's own error code", async () => {
  const cases: [number, string, string][] = [[403, "ASSISTANT_DISABLED", "DENIED"], [404, "SESSION_NOT_FOUND", "NOT_FOUND"], [409, "ALREADY_ANSWERED", "CONFLICT"], [410, "SESSION_EXPIRED", "EXPIRED"], [422, "SECRET_DETECTED", "REJECTED"],
    [429, "RATE_LIMITED", "BUSY"], [503, "STORE_UNAVAILABLE", "UNAVAILABLE"], [500, "", "SERVER"], [413, "BODY_TOO_LARGE", "REJECTED"], [411, "LENGTH_REQUIRED", "REJECTED"]];
  for (const [status, code, expected] of cases) {
    fakeFetch(() => json(code ? { detail: { schema_version: "P19_V1", code } } : { detail: "boom" }, status));
    expect(await kind(api.getUsage()), String(status)).toBe(`${expected}:${code}:${status}`);
  }
  fakeFetch(() => json({ detail: { schema_version: "P19_V1", code: "RATE_LIMITED" } }, 429, { "retry-after": "17" }));
  try { await api.getUsage(); } catch (e) { expect((e as api.AssistantApiError).retryAfter).toBe(17); expect(describeError(e).text).toContain("17 s"); }
  fakeFetch(() => json({ detail: { schema_version: "P19_V1", code: "RATE_LIMITED" } }, 429, { "retry-after": "999999" }));
  try { await api.getUsage(); } catch (e) { expect((e as api.AssistantApiError).retryAfter).toBeNull(); }
});
test("a body the contract does not accept is INVALID_RESPONSE and never reaches the page", async () => {
  fakeFetch(() => json({ ...fx.capabilities, surprise: true })); expect(await kind(api.getCapabilities())).toBe("INVALID_RESPONSE::200");
  fakeFetch(() => new Response("<html>proxy error</html>", { status: 200, headers: { "content-type": "text/html" } })); expect(await kind(api.getCapabilities())).toBe("INVALID_RESPONSE::200");
  fakeFetch(() => new Response("not json", { status: 200, headers: { "content-type": "application/json" } })); expect(await kind(api.getCapabilities())).toBe("INVALID_RESPONSE::200");
  fakeFetch(() => new Response("x".repeat(2_100_000), { status: 200, headers: { "content-type": "application/json" } })); expect(await kind(api.getCapabilities())).toBe("INVALID_RESPONSE::200");
  fakeFetch(() => json(fx.capabilities, 201)); expect(await kind(api.getCapabilities())).toBe("INVALID_RESPONSE::201");
  fakeFetch(() => json({ ...fx.investigate_answer, state: "HACKED" })); expect(await kind(api.runAnswer({ session_id: fx.investigate_plan.session_id, plan_id: fx.investigate_plan.plan_id }))).toBe("INVALID_RESPONSE::200");
});
test("network failure is OFFLINE, an aborted request is an AbortError (never an error to show), and an already-aborted signal sends nothing", async () => {
  fakeFetch(() => { throw new TypeError("Failed to fetch"); }); expect(await kind(api.getUsage())).toBe("OFFLINE::");
  const calls = fakeFetch(() => json(fx.usage)); const ctl = new AbortController(); ctl.abort();
  await expect(api.getUsage(ctl.signal)).rejects.toMatchObject({ name: "AbortError" }); expect(calls).toHaveLength(0);
  (globalThis as Any).fetch = (_u: string, init: RequestInit) => new Promise((_res, rej) => init.signal!.addEventListener("abort", () => rej(new DOMException("aborted", "AbortError"))));
  const c2 = new AbortController(); const pending = api.getUsage(c2.signal); setTimeout(() => c2.abort(), 20);
  await expect(pending).rejects.toMatchObject({ name: "AbortError" });
});

test("planning, answers and citation rechecks can finish within the server's 90s deadline before client timeout", async () => {
  const originalSet = globalThis.setTimeout, originalClear = globalThis.clearTimeout;
  try {
    for (const operation of ["plan", "answer", "citation"]) {
      const timers: { at: number; run: () => void }[] = [];
      globalThis.setTimeout = ((run: () => void, ms = 0) => { timers.push({ at: ms, run }); return 1; }) as unknown as typeof originalSet;
      globalThis.clearTimeout = (() => undefined) as typeof originalClear;
      let finish!: (value: Response) => void, signal: AbortSignal | null = null;
      fakeFetch(call => { signal = call.init.signal as AbortSignal; return new Promise<Response>(resolve => { finish = resolve; }); });
      const pending = operation === "plan" ? api.createPlan(fx.investigate_request) : operation === "answer" ? api.runAnswer({ session_id: fx.investigate_plan.session_id, plan_id: fx.investigate_plan.plan_id }) : api.getCitation(fx.investigate_plan.session_id, fx.citation_evidence_id);
      for (const timer of timers.filter(t => t.at <= 90_000)) timer.run();
      expect(signal, operation).not.toBeNull();
      expect((signal as unknown as AbortSignal).aborted, operation).toBe(false);
      expect(timers.every(t => t.at > 90_000 && t.at <= 120_000), operation).toBe(true);
      finish(json(operation === "plan" ? fx.investigate_plan : operation === "answer" ? fx.investigate_answer : fx.citation));
      await expect(pending).resolves.toBeDefined();
    }
  } finally { globalThis.setTimeout = originalSet; globalThis.clearTimeout = originalClear; }
});
test("the fixture-universe helper reads only validated ticker / listing / name / sector and degrades to UNAVAILABLE", async () => {
  fakeFetch(() => json({ schema_version: "P05_V1", rights_mode: "SYNTHETIC_ONLY", data: { items: [{ ticker: "AAA", listing_id: "NSE:AAA", name: "Alpha <b>", sector: "Technology", rights_mode: "SYNTHETIC_ONLY", last_price: 1, evil: "<script>" }] } }));
  expect(await api.getUniverse()).toEqual([{ ticker: "AAA", listing_id: "NSE:AAA", name: "Alpha <b>", sector: "Technology" }]);
  fakeFetch(() => json({ data: { items: [{ ticker: "A A", listing_id: "x" }] }, rights_mode: "SYNTHETIC_ONLY" })); expect(await kind(api.getUniverse())).toBe("INVALID_RESPONSE::");
  fakeFetch(() => json({ detail: { code: "SERVING_DISABLED" } }, 403)); expect(await kind(api.getUniverse())).toBe("UNAVAILABLE::");
});
test("every typed error code and every fallback has wording; a denial and a secret are recognised", () => {
  for (const code of ERROR_CODES) {
    const e = describeError(new api.AssistantApiError("REJECTED", code, 422));
    expect(e.text.length, code).toBeGreaterThan(20);
    expect(e.text, code).not.toMatch(/undefined|\[object/);
  }
  for (const f of FALLBACKS) expect(FALLBACK_TEXT[f].length).toBeGreaterThan(30);
  expect(describeError(new api.AssistantApiError("DENIED", "ASSISTANT_DISABLED", 403)).denied).toBe(true);
  expect(describeError(new api.AssistantApiError("REJECTED", "SECRET_DETECTED", 422))).toMatchObject({ clearSensitive: true, field: "question" });
  expect(describeError(new api.AssistantApiError("REJECTED", "PERSONAL_DATA_DETECTED", 422)).clearSensitive).toBe(true);
  expect(describeError(new api.AssistantApiError("REJECTED", "AS_OF_IN_FUTURE", 422)).field).toBe("as-of");
  expect(describeError(new api.AssistantApiError("BUSY", "RATE_LIMITED", 429)).denied).toBe(false);
  for (const code of ["WORKSPACE_REBOUND", "CAPABILITY_SCOPE_CHANGED"] as const) {
    expect(describeError(new api.AssistantApiError("CONFLICT", code, 409))).toMatchObject({ denied: true, clearSensitive: false });
    expect(describeError(new api.AssistantApiError("CONFLICT", code, 409)).text).toContain("build a new plan");
  }
  expect(describeError(new Error("x")).text).toContain("Unexpected");
  expect(Object.keys(CLAIM_LABEL).sort()).toEqual(["MODEL_INFERENCE", "QUANT_MEASUREMENT", "RESEARCH_HYPOTHESIS", "UNVERIFIED_REPORT", "VERIFIED_SOURCE"]);
  expect(CLAIM_LABEL.MODEL_INFERENCE.group).toBe("INTERPRETATION"); expect(CLAIM_LABEL.RESEARCH_HYPOTHESIS.group).toBe("INTERPRETATION");
  expect(CLAIM_LABEL.VERIFIED_SOURCE.group).toBe("FACT"); expect(CLAIM_LABEL.QUANT_MEASUREMENT.group).toBe("FACT"); expect(CLAIM_LABEL.UNVERIFIED_REPORT.group).toBe("UNVERIFIED");
});
