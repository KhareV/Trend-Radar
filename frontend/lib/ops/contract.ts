/** P20_V1 is a content-free, private fixture health view. Reject drift instead of guessing. */
export const COMPONENTS = ["api", "configuration", "publication", "snapshot", "source_rights", "providers", "jobs", "backup", "monitor", "research", "assistant"] as const;
export type Component = typeof COMPONENTS[number];
export type Status = "AVAILABLE" | "DEGRADED" | "UNAVAILABLE" | "DISABLED" | "UNCONFIGURED" | "BLOCKED";
export type Health = { component: Component; status: Status; last_success: string | null; latency: number | null; coverage: Record<string, number | string | null>; rights_mode: "SYNTHETIC_ONLY" | "UNCONFIGURED" | "BLOCKED"; alert_level: "INFO" | "WARNING" | "CRITICAL"; reason: string };
export type HealthResponse = { schema_version: "P20_V1"; mode: "DISPOSABLE_FIXTURE"; measured_at: string; components: Health[]; production_authorization: "BLOCKED"; authentication: "FIXTURE_CAPABILITY_ONLY_NOT_PRODUCTION_IDENTITY"; infrastructure_not_predictive_validation: true; limits: Record<string, number>; optional_components: Record<string, string> };

const record = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const keys = (v: Record<string, unknown>, expected: string[]) => Object.keys(v).length === expected.length && Object.keys(v).every(k => expected.includes(k));
const one = <T extends string>(v: unknown, values: readonly T[]): v is T => typeof v === "string" && values.includes(v as T);
const utc = (v: unknown): v is string => typeof v === "string" && v.length <= 40 && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(v) && Number.isFinite(Date.parse(v)) && new Date(v).toISOString().slice(0, 10) === v.slice(0, 10);
const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const token = (v: unknown) => typeof v === "string" && v.length > 0 && v.length <= 80 && /^[A-Z0-9_]+$/.test(v);
const boundedMap = (v: unknown, max: number, value: (v: unknown) => boolean): v is Record<string, never> => record(v) && Object.keys(v).length <= max && Object.entries(v).every(([k, x]) => /^[a-z][a-z0-9_]{0,63}$/.test(k) && value(x));

export function parseHealth(v: unknown): HealthResponse {
  if (!record(v) || !keys(v, ["schema_version", "mode", "measured_at", "components", "production_authorization", "authentication", "infrastructure_not_predictive_validation", "limits", "optional_components"]) ||
    v.schema_version !== "P20_V1" || v.mode !== "DISPOSABLE_FIXTURE" || !utc(v.measured_at) || v.production_authorization !== "BLOCKED" ||
    v.authentication !== "FIXTURE_CAPABILITY_ONLY_NOT_PRODUCTION_IDENTITY" || v.infrastructure_not_predictive_validation !== true ||
    !Array.isArray(v.components) || v.components.length > 16 ||
    !boundedMap(v.limits, 16, x => Number.isSafeInteger(x) && (x as number) >= 0) ||
    !boundedMap(v.optional_components, 10, x => token(x))) throw new Error("INVALID_OPS_HEALTH");
  const seen = new Set<string>();
  for (const c of v.components) {
    if (!record(c) || !keys(c, ["component", "status", "last_success", "latency", "coverage", "rights_mode", "alert_level", "reason"]) ||
      !one(c.component, COMPONENTS) || seen.has(c.component) || !one(c.status, ["AVAILABLE", "DEGRADED", "UNAVAILABLE", "DISABLED", "UNCONFIGURED", "BLOCKED"] as const) ||
      !(c.last_success === null || utc(c.last_success)) || !(c.latency === null || (finite(c.latency) && c.latency >= 0)) ||
      !boundedMap(c.coverage, 12, x => x === null || (typeof x === "string" && x.length <= 128 && /^[A-Za-z0-9_.:-]*$/.test(x)) || (finite(x) && Math.abs(x) <= 1e12)) ||
      !one(c.rights_mode, ["SYNTHETIC_ONLY", "UNCONFIGURED", "BLOCKED"] as const) || !one(c.alert_level, ["INFO", "WARNING", "CRITICAL"] as const) || !token(c.reason) ||
      (c.status === "AVAILABLE" && c.rights_mode !== "SYNTHETIC_ONLY")) throw new Error("INVALID_OPS_HEALTH");
    seen.add(c.component);
  }
  if (!seen.has("api") || !seen.has("configuration")) throw new Error("INVALID_OPS_HEALTH");
  return v as HealthResponse;
}
