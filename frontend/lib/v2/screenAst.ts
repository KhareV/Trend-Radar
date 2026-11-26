/** P08 typed, bounded screening rules over one verified P05 generation. */
import registryJson from "../../../shared/p08_screen_fields.json";
import type { ApiEnvelope, CompleteGeneration, ServingItem } from "./contracts";
import { canonical, sha256 } from "./validation";

export type Truth = true | false | null;
export type PredicateOp = "eq" | "in" | "gte" | "lte" | "between" | "is_missing" | "is_valid";
export type ScreenNode = { kind: "group"; op: "and" | "or" | "not"; children: ScreenNode[] } | { kind: "predicate"; field: string; op: PredicateOp; value?: string | number | boolean | Array<string | number | boolean>; unit?: string };
export interface ScreenAST { version: "P08_AST_V1"; root: ScreenNode; sort: Array<{ field: string; direction: "asc" | "desc" }>; columns: string[]; limit: number; rank_scope: "UNIVERSE" | "SECTOR" }
export interface ScreenRow { item: ServingItem; values: Record<string, string | number | boolean | null> }
export interface ScreenData { screen_version: "P08_AST_V1"; field_registry_version: "P08_FIELDS_V1"; rule_hash: string; items: ScreenRow[]; total: number; eligible: number; excluded: number; unknown: number; columns: string[]; sort: ScreenAST["sort"]; limit: number; rank_scope: ScreenAST["rank_scope"]; rank_basis: string }
export type ScreenEnvelope = ApiEnvelope<ScreenData>;
export class ScreenRightsError extends Error { constructor() { super("Screening rights blocked"); } }

type FieldSpec = { type: "string" | "number" | "boolean"; unit: string; operators: string[]; bounds: number[] | null; method: string; null_meaning: string };
const registry = registryJson as { version: string; screen_version: string; limits: Record<string, number>; defaults: { sort: ScreenAST["sort"]; columns: string[]; limit: number; rank_scope: ScreenAST["rank_scope"] }; rank_basis: Record<string, string>; fields: Record<string, FieldSpec> };
export const SCREEN_FIELDS = registry.fields;
export const SCREEN_LIMITS = registry.limits;
export const SCREEN_REGISTRY_VERSION = registry.version;
export const DEFAULT_SCREEN: ScreenAST = { version: "P08_AST_V1", root: { kind: "group", op: "and", children: [{ kind: "predicate", field: "composite_score", op: "is_valid" }] }, sort: registry.defaults.sort, columns: registry.defaults.columns, limit: registry.defaults.limit, rank_scope: registry.defaults.rank_scope };

function object(value: unknown): Record<string, unknown> { if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Screen must be an object"); return value as Record<string, unknown>; }
function keys(value: Record<string, unknown>, allowed: string[]): void { if (Object.keys(value).some(key => !allowed.includes(key))) throw new Error("Unsupported screen property"); }
function validUnicode(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    const unit = value.charCodeAt(i);
    if (unit >= 0xd800 && unit <= 0xdbff) {
      if (++i >= value.length || value.charCodeAt(i) < 0xdc00 || value.charCodeAt(i) > 0xdfff) return false;
    } else if (unit >= 0xdc00 && unit <= 0xdfff) return false;
  }
  return true;
}
function atom(value: unknown, spec: FieldSpec): string | number | boolean {
  if (spec.type === "number") {
    if (typeof value !== "number" || !Number.isFinite(value) || value < spec.bounds![0] || value > spec.bounds![1]) throw new Error("Invalid numeric screening value");
    return value;
  }
  if (spec.type === "boolean") { if (typeof value !== "boolean") throw new Error("Invalid boolean screening value"); return value; }
  if (typeof value !== "string" || value.length > registry.limits.string_length || /[\u0000-\u001f]/.test(value) || !validUnicode(value)) throw new Error("Invalid text screening value");
  return value;
}
function node(raw: unknown, depth: number, tally: { count: number }): ScreenNode {
  if (depth > registry.limits.depth || ++tally.count > registry.limits.nodes) throw new Error("Screen rule limit exceeded");
  const value = object(raw);
  if (value.kind === "group") {
    keys(value, ["kind", "op", "children"]);
    if (!(["and", "or", "not"] as unknown[]).includes(value.op) || !Array.isArray(value.children) || value.children.length < 1 || value.children.length > registry.limits.children || (value.op === "not" && value.children.length !== 1)) throw new Error("Invalid screening group");
    return { kind: "group", op: value.op as "and" | "or" | "not", children: value.children.map(child => node(child, depth + 1, tally)) };
  }
  if (value.kind !== "predicate") throw new Error("Invalid screening node");
  keys(value, ["kind", "field", "op", "value", "unit"]);
  if (typeof value.field !== "string" || !Object.hasOwn(registry.fields, value.field)) throw new Error("Unsupported screening field");
  const spec = registry.fields[value.field];
  if (typeof value.op !== "string" || !spec.operators.includes(value.op)) throw new Error("Unsupported screening operator");
  if (value.unit !== undefined && value.unit !== spec.unit) throw new Error("Screening unit mismatch");
  const op = value.op as PredicateOp;
  if (op === "is_missing" || op === "is_valid") { if ("value" in value) throw new Error("Unexpected screening value"); return { kind: "predicate", field: value.field, op, ...(value.unit !== undefined ? { unit: spec.unit } : {}) }; }
  let parsed: string | number | boolean | Array<string | number | boolean>;
  if (op === "in" || op === "between") {
    if (!Array.isArray(value.value) || value.value.length < 1 || value.value.length > (op === "between" ? 2 : registry.limits.in_values) || (op === "between" && value.value.length !== 2)) throw new Error("Invalid screening list");
    parsed = value.value.map(item => atom(item, spec));
    if (op === "between" && (spec.type !== "number" || (parsed[0] as number) > (parsed[1] as number))) throw new Error("Invalid screening range");
  } else parsed = atom(value.value, spec);
  return { kind: "predicate", field: value.field, op, value: parsed, ...(value.unit !== undefined ? { unit: spec.unit } : {}) };
}
/** Normalize optional defaults and reject unknown, oversized or nonfinite input before use. */
export function validateScreen(raw: unknown): ScreenAST {
  let source: string;
  try { source = JSON.stringify(raw); } catch { throw new Error("Screen cannot be serialized"); }
  if (!source || new TextEncoder().encode(source).byteLength > registry.limits.bytes) throw new Error("Screen query too large");
  const value = object(raw);
  keys(value, ["version", "root", "sort", "columns", "limit", "rank_scope"]);
  if (value.version !== "P08_AST_V1") throw new Error("Unsupported screen schema");
  const root = node(value.root, 1, { count: 0 });
  const sortRaw = value.sort === undefined ? registry.defaults.sort : value.sort;
  if (!Array.isArray(sortRaw) || sortRaw.length < 1 || sortRaw.length > registry.limits.sort) throw new Error("Invalid screen sort");
  const seenSort = new Set<string>();
  const sort = sortRaw.map(rawItem => {
    const item = object(rawItem); keys(item, ["field", "direction"]);
    if (typeof item.field !== "string" || !Object.hasOwn(registry.fields, item.field) || seenSort.has(item.field) || (item.direction !== "asc" && item.direction !== "desc")) throw new Error("Invalid screen sort");
    seenSort.add(item.field); return { field: item.field, direction: item.direction as "asc" | "desc" };
  });
  const columnsRaw = value.columns === undefined ? registry.defaults.columns : value.columns;
  if (!Array.isArray(columnsRaw) || columnsRaw.length < 1 || columnsRaw.length > registry.limits.columns || columnsRaw.some(field => typeof field !== "string" || !Object.hasOwn(registry.fields, field)) || new Set(columnsRaw).size !== columnsRaw.length) throw new Error("Invalid screen columns");
  const limit = value.limit === undefined ? registry.defaults.limit : value.limit;
  if (typeof limit !== "number" || !Number.isSafeInteger(limit) || limit < 1 || limit > registry.limits.limit) throw new Error("Invalid screen limit");
  const rankScope = value.rank_scope === undefined ? registry.defaults.rank_scope : value.rank_scope;
  if (rankScope !== "UNIVERSE" && rankScope !== "SECTOR") throw new Error("Invalid rank scope");
  return { version: "P08_AST_V1", root, sort, columns: [...columnsRaw] as string[], limit, rank_scope: rankScope };
}

export function evaluateNode(rule: ScreenNode, values: Record<string, string | number | boolean | null>): Truth {
  if (rule.kind === "group") {
    const results = rule.children.map(child => evaluateNode(child, values));
    if (rule.op === "not") return results[0] === null ? null : !results[0];
    if (rule.op === "and") return results.includes(false) ? false : results.includes(null) ? null : true;
    return results.includes(true) ? true : results.includes(null) ? null : false;
  }
  const actual = values[rule.field] ?? null;
  if (rule.op === "is_missing") return actual === null;
  if (rule.op === "is_valid") return actual !== null;
  if (actual === null) return null;
  if (rule.op === "eq") return actual === rule.value;
  if (rule.op === "in") return (rule.value as Array<string | number | boolean>).includes(actual);
  if (typeof actual !== "number") return null;
  if (rule.op === "gte") return actual >= (rule.value as number);
  if (rule.op === "lte") return actual <= (rule.value as number);
  const [low, high] = rule.value as number[]; return actual >= low && actual <= high;
}

function compareText(a: string, b: string): number { const left = Array.from(a, x => x.codePointAt(0)!), right = Array.from(b, x => x.codePointAt(0)!); for (let i = 0; i < Math.min(left.length, right.length); i++) if (left[i] !== right[i]) return left[i] - right[i]; return left.length - right.length; }
function rankValues(rows: ScreenRow[], source: "composite_score" | "rs_rank", scope: ScreenAST["rank_scope"]): Map<string, number> {
  const groups = new Map<string, ScreenRow[]>();
  for (const row of rows) {
    const key = scope === "UNIVERSE" ? "all" : row.item.sector;
    if (key == null || typeof row.values[source] !== "number") continue;
    const group = groups.get(key) ?? []; group.push(row); groups.set(key, group);
  }
  const result = new Map<string, number>();
  for (const group of groups.values()) {
    group.sort((a, b) => (b.values[source] as number) - (a.values[source] as number) || compareText(a.item.listing_id, b.item.listing_id));
    let previous: number | null = null, rank = 0;
    group.forEach((row, index) => { const value = row.values[source] as number; if (previous === null || value !== previous) rank = index + 1; result.set(row.item.listing_id, rank); previous = value; });
  }
  return result;
}
function turnover(item: ServingItem, asOf: string): number | null {
  const bars = item.chart;
  if (!Array.isArray(bars) || bars.length < 20 || bars.at(-1)?.session_date !== asOf) return null;
  const last = bars.slice(-20); let total = 0, prior = "";
  for (const bar of last) {
    if (typeof bar.session_date !== "string" || bar.session_date <= prior || typeof bar.close !== "number" || typeof bar.volume !== "number" || !Number.isFinite(bar.close) || !Number.isFinite(bar.volume) || bar.close <= 0 || bar.volume < 0) return null;
    prior = bar.session_date; total += (bar.close * bar.volume) / 20;
  }
  return Number.isFinite(total) ? total : null;
}
function observedReturn(item: ServingItem, asOf: string): number | null {
  const bars = item.chart?.slice(-2);
  if (!bars || bars.length !== 2 || bars[1].session_date !== asOf || bars[0].session_date >= bars[1].session_date) return null;
  const previous = bars[0].close, current = bars[1].close;
  if (typeof previous !== "number" || typeof current !== "number" || !Number.isFinite(previous) || !Number.isFinite(current) || previous <= 0 || current <= 0) return null;
  const value = (current - previous) / previous;
  // 12-decimal normalization, bit-identical to the API (floor(x*1e12+0.5)/1e12).
  return Number.isFinite(value) && value >= -1 && value <= 1_000_000 ? Math.floor(value * 1e12 + 0.5) / 1e12 : null;
}
export async function evaluateScreen(generation: CompleteGeneration, raw: unknown): Promise<ScreenData> {
  if (!generation.manifest_verified || generation.envelope.quality.expected_count !== generation.envelope.quality.accounted_count || generation.envelope.data.items.length !== generation.envelope.quality.eligible_count || generation.envelope.rights_mode !== "SYNTHETIC_ONLY") throw new Error("Incomplete or rights-blocked generation");
  const screen = validateScreen(raw), items = generation.envelope.data.items;
  const nodeCount = (rule: ScreenNode): number => rule.kind === "predicate" ? 1 : 1 + rule.children.reduce((sum, child) => sum + nodeCount(child), 0);
  if (items.length > registry.limits.universe || items.length * nodeCount(screen.root) > registry.limits.evaluations || items.reduce((n, item) => n + (item.chart?.length ?? 0), 0) > registry.limits.chart_bars) throw new Error("Screen evaluation limit exceeded");
  const rows: ScreenRow[] = items.map(item => ({ item, values: { listing_id: item.listing_id, ticker: item.ticker, name: item.name ?? null, sector: item.sector ?? null, last_price: item.last_price ?? null, rs_rank: item.rs_rank ?? null, composite_score: item.composite_score ?? null, trend_template_pass: item.trend_template_pass ?? null, vcp_detected: item.vcp_detected ?? null, avg_turnover_20: turnover(item, generation.envelope.as_of_session_date), return_1_fraction: observedReturn(item, generation.envelope.as_of_session_date), composite_rank: null, rs_rank_position: null } }));
  const scoreRanks = rankValues(rows, "composite_score", screen.rank_scope), rsRanks = rankValues(rows, "rs_rank", screen.rank_scope);
  for (const row of rows) { row.values.composite_rank = scoreRanks.get(row.item.listing_id) ?? null; row.values.rs_rank_position = rsRanks.get(row.item.listing_id) ?? null; }
  let excluded = 0, unknown = 0;
  const matched = rows.filter(row => { const value = evaluateNode(screen.root, row.values); if (value === false) excluded++; if (value === null) unknown++; return value === true; });
  matched.sort((a, b) => { for (const choice of screen.sort) { const left = a.values[choice.field], right = b.values[choice.field]; if (left == null && right == null) continue; if (left == null) return 1; if (right == null) return -1; const diff = typeof left === "string" && typeof right === "string" ? compareText(left, right) : typeof left === "boolean" && typeof right === "boolean" ? Number(left) - Number(right) : (left as number) - (right as number); if (diff) return diff * (choice.direction === "asc" ? 1 : -1); } return compareText(a.item.listing_id, b.item.listing_id); });
  return { screen_version: "P08_AST_V1", field_registry_version: "P08_FIELDS_V1", rule_hash: await sha256(canonical(screen)), items: matched.slice(0, screen.limit), total: matched.length, eligible: items.length, excluded, unknown, columns: screen.columns, sort: screen.sort, limit: screen.limit, rank_scope: screen.rank_scope, rank_basis: registry.rank_basis[screen.rank_scope] };
}

export async function fetchScreen(generation: CompleteGeneration, raw: unknown, signal: AbortSignal): Promise<ScreenEnvelope> {
  const screen = validateScreen(raw), pin = generation.envelope;
  const response = await fetch("/api/v2/screening/evaluate", { method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scan_run_id: pin.scan_run_id, manifest_sha256: pin.manifest_sha256, screen }), signal });
  if (!response.ok) {
    if (response.status === 403) throw new ScreenRightsError();
    throw new Error(`Screen evaluation unavailable (HTTP ${response.status})`);
  }
  const body = object(await response.json()), local = await evaluateScreen(generation, screen);
  for (const field of ["schema_version", "scan_run_id", "manifest_sha256", "universe_revision_id", "as_of_session_date", "published_at", "method_version", "rights_mode"] as const) if (body[field] !== pin[field]) throw new Error("Screen result generation mismatch");
  const data = object(body.data);
  // Response shape must echo the validated request; an unknown column would crash rendering.
  if (canonical(data.columns) !== canonical(local.columns) || canonical(data.sort) !== canonical(local.sort) || data.limit !== local.limit || data.rank_scope !== local.rank_scope || data.rank_basis !== local.rank_basis || data.screen_version !== local.screen_version || data.field_registry_version !== local.field_registry_version) throw new Error("Screen result shape mismatch");
  if (data.rule_hash !== local.rule_hash || data.total !== local.total || data.eligible !== local.eligible || data.excluded !== local.excluded || data.unknown !== local.unknown || canonical(data.items) !== canonical(local.items)) throw new Error("Screen API/offline parity mismatch");
  return body as unknown as ScreenEnvelope;
}
