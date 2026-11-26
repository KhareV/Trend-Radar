import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { MonitorApiError, call, parseAlert, parseAlerts, parseCapabilities, parseCatalysts, parseConsent, parseDigest, parseEvaluate } from "../../lib/monitor/api";

const root = mkdtempSync(join(tmpdir(), "tr-p14-unit-"));
execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_monitor_fixture.py", root], { env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: ["ignore", "ignore", "ignore"] });
const fx = JSON.parse(readFileSync(join(root, "p14.json"), "utf8"));
test.afterAll(() => rmSync(root, { recursive: true, force: true }));
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));

test("real backend responses parse: alerts, detail with audit, evaluation, catalysts, digest, consent and capabilities", () => {
  const alerts = parseAlerts(fx.alerts);
  expect(alerts.map(a => a.evidence_class).sort()).toEqual(["CATALYST", "TECHNICAL_OBSERVATION", "TECHNICAL_OBSERVATION", "VERIFIED_EVENT"].sort().slice(0, alerts.length));
  expect(alerts.every(a => a.display === "SHOWN" && !a.summary.withheld && a.summary.disclosure.toLowerCase().includes("not a recommendation"))).toBe(true);
  const detail = parseAlert(fx.alert_detail);
  expect(detail.audit?.[0].action).toBe("CREATED");
  const evaluation = parseEvaluate(fx.evaluate);
  expect(evaluation.state).toBe("COMPLETED");
  expect(evaluation.created.length).toBe(alerts.length);
  expect(parseEvaluate(fx.evaluate_again).created).toEqual([]);                                                  // a repeat creates nothing
  const catalysts = parseCatalysts(fx.catalysts);
  expect(catalysts.catalysts[0]).toMatchObject({ state: "CONFIRMED", scheduled_at: null, timezone: "NOT_STATED", scheduled_date: "2026-11-10" });
  const digest = parseDigest(fx.digest);
  expect(digest.items.length).toBeGreaterThan(3);
  expect(new Set(digest.items.map(i => i.evidence_class)).has("UNVERIFIED_REPORT")).toBe(true);
  expect(parseDigest(fx.digest_empty).state).toBe("NO_CHANGES");
  expect(parseConsent(fx.consent_after).channels.find(c => c.channel === "EMAIL")).toMatchObject({ state: "GRANTED", effective: false });       // delivery is disabled, so consent is not yet effective
  expect(parseConsent(fx.consent_before).delivery_enabled).toBe(false);
  expect(parseCapabilities(fx.capabilities)).toEqual({ state: "ACTIVE", delivery_enabled: false });
});

test("reschedule and rights changes surface as superseded and withheld, never as plausible live alerts", () => {
  const after = parseAlerts(fx.alerts_after_reschedule);
  expect(after.some(a => a.status === "SUPERSEDED" && a.status_reason === "CATALYST_RESCHEDULED")).toBe(true);
  const withheld = parseAlerts(fx.alerts_rights_withheld);
  const context = withheld.filter(a => a.evidence_class !== "TECHNICAL_OBSERVATION");
  expect(context.length).toBeGreaterThan(0);
  expect(context.every(a => a.display === "WITHHELD" && a.summary.withheld && a.summary.headline === null)).toBe(true);
  expect(parseCatalysts(fx.catalysts_rights_withheld).catalysts).toEqual([]);
});

test("the parsers refuse undeclared fields, wrong enums, contradictory withheld flags and invented times", () => {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const mutations: [string, (v: any) => void, (v: unknown) => unknown][] = [
    ["extra alert field", v => { v.alerts[0].note = "x"; }, parseAlerts],
    ["unknown status", v => { v.alerts[0].status = "SNOOZED"; }, parseAlerts],
    ["unknown class", v => { v.alerts[0].evidence_class = "RECOMMENDATION"; }, parseAlerts],
    ["display/summary disagree", v => { v.alerts[0].display = "WITHHELD"; }, parseAlerts],
    ["bad id", v => { v.alerts[0].alert_id = "alt_x"; }, parseAlerts],
    ["wrong schema", v => { v.schema_version = "P99_V1"; }, parseAlerts],
    ["too many alerts", v => { v.alerts = Array.from({ length: 201 }, () => v.alerts[0]); }, parseAlerts],
    ["invented catalyst time", v => { v.catalysts[0].scheduled_at = "2026-11-10T09:00:00Z"; }, parseCatalysts],
    ["pit eligible catalyst", v => { v.catalysts[0].pit_eligible = true; }, parseCatalysts],
    ["non-synthetic rights", v => { v.rights_mode = "PUBLIC"; }, parseCatalysts],
    ["unknown catalyst state", v => { v.catalysts[0].state = "LIKELY"; }, parseCatalysts],
    ["duplicate digest item", v => { v.items.push(v.items[0]); }, parseDigest],
    ["unknown digest class", v => { v.items[0].evidence_class = "TIP"; }, parseDigest],
    ["digest extra field", v => { v.advice = "buy"; }, parseDigest],
    ["delivery mode other than mock", v => { v.mode = "LIVE"; }, parseConsent],
    ["unknown channel", v => { v.channels[0].channel = "SMS"; }, parseConsent],
  ];
  const sources: Record<string, unknown> = { parseAlerts: fx.alerts, parseCatalysts: fx.catalysts, parseDigest: fx.digest, parseConsent: fx.consent_after };
  for (const [name, mutate, parse] of mutations) {
    const data = clone(sources[parse.name]); mutate(data);
    expect(() => parse(data), name).toThrow();
  }
});

test("format and bidi control characters in server text are stripped before they can reach the DOM", () => {
  const data = clone(fx.alerts); data.alerts[0].summary.headline = "safe‮txet​";
  expect(parseAlerts(data)[0].summary.headline).toBe("safetxet");
});

test("transport failures map to distinct kinds and nothing unvalidated is returned", async () => {
  const original = globalThis.fetch;
  const respond = (status: number, body: unknown) => { globalThis.fetch = (async () => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })) as typeof fetch; };
  try {
    respond(403, { detail: { schema_version: "P14_V1", code: "MONITORING_DISABLED" } });
    await expect(call("/alerts", parseAlerts)).rejects.toMatchObject({ kind: "DISABLED", code: "MONITORING_DISABLED" });
    respond(503, { detail: { schema_version: "P14_V1", code: "MONITORING_NOT_ACTIVE" } });
    await expect(call("/alerts", parseAlerts)).rejects.toMatchObject({ kind: "NOT_ACTIVE" });
    respond(503, { detail: { code: "MONITORING_STORE_BUSY" } });
    await expect(call("/alerts", parseAlerts)).rejects.toMatchObject({ kind: "UNAVAILABLE" });
    respond(401, { detail: { code: "WORKSPACE_KEY_REQUIRED" } });
    await expect(call("/alerts", parseAlerts)).rejects.toMatchObject({ kind: "KEY_REQUIRED" });
    respond(404, { detail: { code: "ALERT_NOT_FOUND" } });
    await expect(call("/alerts/x", parseAlert)).rejects.toMatchObject({ kind: "NOT_FOUND" });
    respond(409, { detail: { code: "ALERT_STATE_FINAL" } });
    await expect(call("/x", parseAlert)).rejects.toMatchObject({ kind: "CONFLICT" });
    respond(422, { detail: { code: "INVALID_QUERY" } });
    await expect(call("/x", parseAlert)).rejects.toMatchObject({ kind: "REJECTED" });
    respond(200, { schema_version: "P14_V1", alerts: [{ nonsense: true }] });
    await expect(call("/alerts", parseAlerts)).rejects.toMatchObject({ kind: "INVALID_RESPONSE" });
    globalThis.fetch = (async () => { throw new TypeError("network down"); }) as typeof fetch;
    await expect(call("/alerts", parseAlerts)).rejects.toMatchObject({ kind: "OFFLINE" });
    globalThis.fetch = ((_: unknown, init?: RequestInit) => new Promise((_resolve, reject) => init?.signal?.addEventListener("abort", () => reject(init.signal!.reason)))) as typeof fetch;
    await expect(call("/alerts", parseAlerts, { timeoutMs: 20 })).rejects.toMatchObject({ kind: "TIMEOUT" });
    let sent: RequestInit | undefined;
    globalThis.fetch = (async (_: unknown, init?: RequestInit) => { sent = init; return new Response(JSON.stringify(fx.alerts), { status: 200 }); }) as typeof fetch;
    await call("/alerts", parseAlerts, { key: "k".repeat(40) });
    expect(sent?.cache).toBe("no-store");
    expect((sent?.headers as Record<string, string>)["X-TR-Workspace"]).toBe("k".repeat(40));
    expect(new MonitorApiError("OFFLINE").kind).toBe("OFFLINE");
  } finally { globalThis.fetch = original; }
});
