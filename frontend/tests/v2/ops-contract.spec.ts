import { expect, test } from "@playwright/test";
import { parseHealth } from "../../lib/ops/contract";

const base = () => ({ schema_version: "P20_V1", mode: "DISPOSABLE_FIXTURE", measured_at: "2026-11-05T12:00:00Z", components: [
  { component: "api", status: "AVAILABLE", last_success: "2026-11-05T12:00:00Z", latency: 3, coverage: { requests: 2 }, rights_mode: "SYNTHETIC_ONLY", alert_level: "INFO", reason: "OK" },
  { component: "configuration", status: "BLOCKED", last_success: null, latency: null, coverage: {}, rights_mode: "BLOCKED", alert_level: "WARNING", reason: "NO_PRODUCTION_APPROVAL" },
], production_authorization: "BLOCKED", authentication: "FIXTURE_CAPABILITY_ONLY_NOT_PRODUCTION_IDENTITY", infrastructure_not_predictive_validation: true, limits: { max_jobs: 4 }, optional_components: { assistant: "DISABLED" } });

test("strict fixture contract accepts explicit nulls and denies response drift or false authorizations", () => {
  expect(parseHealth(base()).components).toHaveLength(2);
  for (const mutate of [
    (v: ReturnType<typeof base>) => { v.production_authorization = "APPROVED"; },
    (v: ReturnType<typeof base>) => { v.infrastructure_not_predictive_validation = false; },
    (v: ReturnType<typeof base>) => { v.components[0].latency = Number.POSITIVE_INFINITY; },
    (v: ReturnType<typeof base>) => { v.components[0].rights_mode = "BLOCKED"; },
    (v: ReturnType<typeof base>) => { v.components[0].reason = "secret /tmp/private"; },
    (v: ReturnType<typeof base>) => { Object.assign(v.components[0].coverage, { path: "/tmp/private" }); },
    (v: ReturnType<typeof base>) => { Object.assign(v.components[0].coverage, { comment: "<script>alert(1)</script>" }); },
    (v: ReturnType<typeof base>) => { v.components.push({ ...v.components[0] }); },
  ]) { const v = base(); mutate(v); expect(() => parseHealth(v)).toThrow("INVALID_OPS_HEALTH"); }
  expect(() => parseHealth({ ...base(), fixture_capability: "secret" })).toThrow("INVALID_OPS_HEALTH");
  expect(() => parseHealth({ ...base(), measured_at: "2026-11-05T12:00:00" })).toThrow("INVALID_OPS_HEALTH");
});
