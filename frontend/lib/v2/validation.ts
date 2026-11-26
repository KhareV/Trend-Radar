import { RIGHTS_MODES, SCHEMA_VERSION, type ApiEnvelope, type CompleteGeneration, type Page, type ServingItem } from "./contracts";

export const ITEM_FIELDS = ["listing_id", "ticker", "rights_mode", "name", "sector", "last_price", "rs_rank", "composite_score", "trend_template_pass", "vcp_detected", "chart"];
export function onlyFields(raw: Record<string, unknown>, allowed: string[]): void {
  if (Object.keys(raw).some(key => !allowed.includes(key))) throw new Error("Undeclared response field");
}

export function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Expected object");
  return value as Record<string, unknown>;
}
export function text(value: unknown): string {
  if (typeof value !== "string" || !value.length) throw new Error("Expected nonempty string");
  return value;
}
export function count(value: unknown): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0) throw new Error("Invalid count");
  return value;
}
export function utc(value: unknown): string {
  const result = text(value);
  if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(result) || !Number.isFinite(Date.parse(result)) || new Date(result).toISOString().slice(0, 19) !== result.slice(0, 19)) {
    throw new Error("UTC instant required");
  }
  return result;
}
export function item(value: unknown, run?: string, asOf?: string): ServingItem {
  const row = object(value);
  onlyFields(row, ITEM_FIELDS);
  text(row.listing_id); text(row.ticker);
  if (!RIGHTS_MODES.includes(row.rights_mode as string)) throw new Error("Rights denied");
  void run;
  for (const field of ["name", "sector"]) if (row[field] != null && typeof row[field] !== "string") throw new Error("Invalid text field");
  for (const field of ["last_price", "rs_rank", "composite_score"]) {
    if (row[field] != null && (typeof row[field] !== "number" || !Number.isFinite(row[field]))) throw new Error("Invalid numeric field");
  }
  for (const field of ["trend_template_pass", "vcp_detected"]) {
    if (row[field] != null && typeof row[field] !== "boolean") throw new Error("Invalid boolean field");
  }
  if (row.chart != null) {
    if (!Array.isArray(row.chart) || row.chart.length > 5000) throw new Error("Invalid chart");
    let previous = "";
    for (const value of row.chart) {
      const bar = object(value);
      onlyFields(bar, ["session_date", "open", "high", "low", "close", "volume"]);
      const session = sessionDate(bar.session_date);
      if (asOf && session > asOf) throw new Error("Chart exceeds generation session");
      if (session <= previous) throw new Error("Chart sessions must increase");
      previous = session;
      for (const key of ["open", "high", "low", "close", "volume"]) if (bar[key] != null && (typeof bar[key] !== "number" || !Number.isFinite(bar[key]))) throw new Error("Invalid chart value");
    }
  }
  return row as unknown as ServingItem;
}
export function envelope<T>(value: unknown, parse: (data: unknown, run: string, asOf: string) => T): ApiEnvelope<T> {
  const raw = object(value);
  onlyFields(raw, ["schema_version", "scan_run_id", "universe_revision_id", "as_of_session_date", "published_at", "method_version", "provider_vintages", "manifest_sha256", "rights_mode", "source", "quality", "data"]);
  if (raw.schema_version !== SCHEMA_VERSION || !RIGHTS_MODES.includes(raw.rights_mode as string) || raw.source !== "LIVE") throw new Error("Unsupported schema/source/rights");
  const run = text(raw.scan_run_id);
  text(raw.universe_revision_id); text(raw.method_version); utc(raw.published_at);
  if (!/^[a-f0-9]{64}$/.test(text(raw.manifest_sha256))) throw new Error("Invalid manifest digest");
  const session = sessionDate(raw.as_of_session_date);
  if (Date.parse(raw.published_at as string) > Date.now() + 300_000) throw new Error("Future publication");
  Object.values(object(raw.provider_vintages)).forEach(text);
  const quality = object(raw.quality);
  onlyFields(quality, ["expected_count", "accounted_count", "eligible_count"]);
  count(quality.expected_count); count(quality.accounted_count); count(quality.eligible_count);
  if ((quality.eligible_count as number) > (quality.accounted_count as number) || (quality.accounted_count as number) > (quality.expected_count as number)) throw new Error("Invalid coverage");
  return { ...raw, data: parse(raw.data, run, session) } as unknown as ApiEnvelope<T>;
}
export function page(value: unknown, run: string, asOf: string): Page {
  const raw = object(value);
  onlyFields(raw, ["items", "total_count", "limit", "next_cursor", "order"]);
  if (!Array.isArray(raw.items)) throw new Error("Invalid items");
  const items = raw.items.map(value => item(value, run, asOf));
  const total = count(raw.total_count), limit = count(raw.limit);
  if (limit > 1000 && items.length !== total) throw new Error("Invalid page size");
  if (items.length > total || (limit < items.length && items.length !== total)) throw new Error("Invalid page counts");
  if (raw.next_cursor !== null && typeof raw.next_cursor !== "string") throw new Error("Invalid cursor");
  text(raw.order);
  return { items, total_count: total, limit, next_cursor: raw.next_cursor as string | null, order: raw.order as string };
}
export function metadataKey(value: ApiEnvelope<unknown>): string {
  const { data: _data, ...metadata } = value;
  void _data;
  return canonical(metadata);
}
/** Deterministic key ordering; cache corruption cannot be accepted on a count check alone. */
export function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object") return `{${Object.entries(value).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0).map(([key, v]) => `${JSON.stringify(key)}:${canonical(v)}`).join(",")}}`;
  return JSON.stringify(value);
}
export async function sha256(raw: string): Promise<string> {
  const bytes = new TextEncoder().encode(raw);
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, "0")).join("");
}
export function complete(value: unknown): CompleteGeneration {
  const raw = object(value);
  onlyFields(raw, ["envelope", "stocks", "source_fetched_at", "manifest_verified"]);
  const env = envelope(raw.envelope, page);
  const { quality, data } = env;
  if (quality.expected_count !== quality.accounted_count || data.total_count !== quality.eligible_count || data.items.length !== data.total_count || data.next_cursor !== null) throw new Error("Incomplete generation");
  const ids = new Set(data.items.map(row => row.listing_id));
  const rowsById = new Map(data.items.map(row => [row.listing_id, row]));
  if (ids.size !== data.items.length) throw new Error("Duplicate listing");
  // RSC props require plain objects. Define own keys safely even for unusual listing IDs.
  const stocks: Record<string, ApiEnvelope<ServingItem>> = {};
  for (const [id, value] of Object.entries(object(raw.stocks))) {
    const stock = envelope(value, item);
    if (stock.data.listing_id !== id || !ids.has(id) || metadataKey(stock) !== metadataKey(env)) throw new Error("Mixed stock generation");
    if (canonical(stock.data) !== canonical(rowsById.get(id))) throw new Error("Contradictory stock and leaderboard values");
    Object.defineProperty(stocks, id, { value: stock, enumerable: true, writable: true, configurable: true });
  }
  const fetched = utc(raw.source_fetched_at);
  if (Date.parse(fetched) > Date.now() + 300_000 || typeof raw.manifest_verified !== "boolean") throw new Error("Invalid cache metadata");
  return { envelope: env, stocks, source_fetched_at: fetched, manifest_verified: raw.manifest_verified };
}

function sessionDate(value: unknown): string {
  const session = text(value);
  if (!/^\d{4}-\d\d-\d\d$/.test(session) || !Number.isFinite(Date.parse(`${session}T00:00:00Z`)) || new Date(`${session}T00:00:00Z`).toISOString().slice(0, 10) !== session) throw new Error("Invalid session date");
  return session;
}
