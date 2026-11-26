/** Strict parsers for the P16 research-laboratory contract. Closed top-level shapes, checked enums, finite numbers, control/bidi characters stripped, bounded depth/breadth/node budget.
 *  A response whose `claims` has any true value is rejected. Deep numeric blocks are bounded JSON in which every `state` is an enum and a `value` exists only beside AVAILABLE. */
import { count, object, onlyFields, text } from "../v2/validation";

export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
export const LAB = "P16_V1";
const CONTROL = /[​-‏‪-‮⁦-⁩﻿\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g;
export const free = (v: unknown, max = 400): string => { if (typeof v !== "string" || v.length > max) throw new Error("text"); return v.replace(CONTROL, ""); };
export const nullable = <T,>(v: unknown, f: (x: unknown) => T): T | null => (v === null || v === undefined ? null : f(v));
export const list = <T,>(v: unknown, cap: number, f: (x: unknown, i: number) => T): T[] => { if (!Array.isArray(v) || v.length > cap) throw new Error("list"); return v.map(f); };
export const bool = (v: unknown): boolean => { if (typeof v !== "boolean") throw new Error("bool"); return v; };
export const num = (v: unknown): number => { if (typeof v !== "number" || !Number.isFinite(v)) throw new Error("number"); return v; };
export const oneOf = <T extends string>(v: unknown, options: readonly T[]): T => { if (typeof v !== "string" || !options.includes(v as T)) throw new Error("enum"); return v as T; };
export const instant = (v: unknown): string => { const s = free(v, 40); if (!Number.isFinite(Date.parse(s))) throw new Error("time"); return s; };
export const day = (v: unknown): string => { const s = free(v, 10); if (!/^\d{4}-\d\d-\d\d$/.test(s) || !Number.isFinite(Date.parse(`${s}T00:00:00Z`))) throw new Error("date"); return s; };
export const hash = (v: unknown): string => { const s = free(v, 64); if (!/^[0-9a-f]{64}$/.test(s)) throw new Error("hash"); return s; };
export const idText = (v: unknown, max = 80): string => { const s = free(v, max); if (!s.length) throw new Error("id"); return s; };
/** A decimal string or finite number, kept for display and charting. */
export const numish = (v: unknown): number => { const n = typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v) ? Number(v) : v; return num(n); };

const NODE_BUDGET = 400_000;
/** Bounded, control-stripped JSON: depth, breadth, string length and total node count are capped so a hostile response cannot exhaust the page. */
export function json(v: unknown, depth = 10, budget = { n: NODE_BUDGET }): Json {
  if (--budget.n < 0) throw new Error("budget");
  if (v === null || typeof v === "boolean") return v;
  if (typeof v === "number") { if (!Number.isFinite(v)) throw new Error("number"); return v; }
  if (typeof v === "string") return free(v, 4000);
  if (depth <= 0) throw new Error("depth");
  if (Array.isArray(v)) { if (v.length > 5000) throw new Error("breadth"); return v.map(x => json(x, depth - 1, budget)); }
  if (typeof v === "object") {
    const entries = Object.entries(v as Record<string, unknown>);
    if (entries.length > 400) throw new Error("breadth");
    return Object.fromEntries(entries.map(([k, x]) => [free(k, 80), json(x, depth - 1, budget)]));
  }
  throw new Error("json");
}
export const jobject = (v: unknown, depth = 10): Record<string, Json> => { const r = json(v, depth); if (r === null || typeof r !== "object" || Array.isArray(r)) throw new Error("object"); return r as Record<string, Json>; };

export const STATES = ["AVAILABLE", "UNDEFINED", "INSUFFICIENT_SAMPLE", "UNAVAILABLE", "PASSED", "FAILED"] as const;      // PASSED/FAILED belong to coverage gates, which carry no value
/** Every object that declares a `state` has a known one, and a `value` is a number exactly when AVAILABLE (never 0 or a placeholder beside an unavailable state). */
export function checkStates(j: Json): void {
  if (Array.isArray(j)) { j.forEach(checkStates); return; }
  if (j === null || typeof j !== "object") return;
  const o = j as Record<string, Json>;
  if ("state" in o && typeof o.state === "string" && o.state !== "NO_SELECTION") {
    if (!(STATES as readonly string[]).includes(o.state)) throw new Error("state");
    if ("value" in o && (o.value === null) !== (o.state !== "AVAILABLE")) throw new Error("value beside a non-available state");
    if ("value" in o && o.state === "AVAILABLE" && typeof o.value !== "number") throw new Error("an available value is a number");
  }
  Object.values(o).forEach(checkStates);
}
/** No claim anywhere in a response may be true. */
export function claims(v: unknown): Record<string, boolean> {
  const o = object(v);
  const out = Object.fromEntries(Object.entries(o).map(([k, x]) => [free(k, 60), bool(x)]));
  if (Object.values(out).some(Boolean)) throw new Error("an unsupported claim");
  return out;
}
export function noTrueClaims(j: Json): void {
  if (Array.isArray(j)) { j.forEach(noTrueClaims); return; }
  if (j && typeof j === "object") for (const [k, x] of Object.entries(j)) { if (k === "claims") claims(x); else noTrueClaims(x); }
}
export const reasonText = (r: string | null | undefined): string => (r ?? "").replaceAll("_", " ").toLowerCase();
export { count, object, onlyFields, text };
