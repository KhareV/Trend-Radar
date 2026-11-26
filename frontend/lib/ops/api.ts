import { parseHealth, type HealthResponse } from "./contract";

export async function readHealth(signal: AbortSignal): Promise<HealthResponse> {
  const response = await fetch("/api/v2/ops/health", { method: "GET", signal, cache: "no-store", credentials: "omit", headers: { Accept: "application/json" } });
  if (!response.ok) {
    if (response.status === 401 || response.status === 403 || response.status === 404) throw new Error("DENIED");
    throw new Error("UNAVAILABLE");
  }
  const contentType = response.headers.get("content-type") || "";
  if (!contentType.toLowerCase().includes("application/json")) throw new Error("INVALID_OPS_HEALTH");
  const raw = await response.text();
  if (raw.length > 24_000) throw new Error("INVALID_OPS_HEALTH");
  try { return parseHealth(JSON.parse(raw)); } catch { throw new Error("INVALID_OPS_HEALTH"); }
}
