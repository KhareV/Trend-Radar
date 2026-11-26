/** Display helpers. A number is always shown with its state: an undefined value is words and a reason, never a zero or a bare dash. */
import { reasonText, type Json } from "./parse";

export type Obj = Record<string, Json>;
export const isObj = (v: Json | undefined): v is Obj => v !== null && v !== undefined && typeof v === "object" && !Array.isArray(v);
export const at = (v: Json | undefined, ...path: string[]): Json | undefined => { let c: Json | undefined = v; for (const k of path) { if (!isObj(c)) return undefined; c = c[k]; } return c; };
export const asNum = (v: Json | undefined): number | null => (typeof v === "number" && Number.isFinite(v) ? v : typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v) ? Number(v) : null);
export const asStr = (v: Json | undefined): string => (typeof v === "string" ? v : typeof v === "number" || typeof v === "boolean" ? String(v) : "");
export const pct = (v: number | null | undefined, d = 2) => v == null || !Number.isFinite(v) ? "undefined (not reported)" : `${(v * 100).toFixed(d)}%`;
export const fixed = (d: number) => (v: number) => v.toFixed(d);
export const plain = (v: number) => (Number.isInteger(v) ? String(v) : String(Number(v.toPrecision(6))));
export const money = (v: number | null | undefined) => v == null || !Number.isFinite(v) ? "undefined (not reported)" : v.toLocaleString("en-IN", { maximumFractionDigits: 2 });
export type Fmt = (v: number) => string;
const STATE_WORD: Record<string, string> = { UNDEFINED: "undefined", INSUFFICIENT_SAMPLE: "insufficient sample", UNAVAILABLE: "unavailable" };
export const stateWord = (state: string): string => STATE_WORD[state] ?? reasonText(state);
/** `value` with its state: "1.23%" when available, otherwise "undefined (reason)". */
export function metric(m: Json | undefined, fmt: Fmt = plain, key = "value"): string {
  if (!isObj(m)) return "not reported";
  const state = asStr(m.state) || "AVAILABLE";
  if (state === "AVAILABLE") { const n = asNum(m[key]); return n === null ? "not reported" : fmt(n); }
  return `${stateWord(state)}${m.reason ? ` (${reasonText(asStr(m.reason))})` : ""}`;
}
export const available = (m: Json | undefined, key = "value"): number | null => (isObj(m) && (asStr(m.state) || "AVAILABLE") === "AVAILABLE" ? asNum(m[key]) : null);
const IST = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
/** The exact UTC instant, with the India local date and time beside it. */
export function utcIst(s: string | undefined): string {
  if (!s) return "undefined (not reported)"; const ms = Date.parse(s); if (!Number.isFinite(ms)) return s;
  const p = Object.fromEntries(IST.formatToParts(new Date(ms)).map(x => [x.type, x.value]));
  return `${new Date(ms).toISOString().slice(0, 19)}Z · IST ${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`;
}
export const istDate = (s: string | undefined): string => { const ms = Date.parse(s ?? ""); if (!Number.isFinite(ms)) return ""; const p = Object.fromEntries(IST.formatToParts(new Date(ms)).map(x => [x.type, x.value])); return `${p.year}-${p.month}-${p.day}`; };
export const words = (s: string | null | undefined) => (s ?? "").replaceAll("_", " ").toLowerCase();
export const paramText = (p: Record<string, number>) => Object.entries(p).map(([k, v]) => `${k} ${plain(v)}`).join(", ");
export const dec = (v: Json | undefined, d = 2): string => { const n = asNum(v); return n === null ? "undefined (not reported)" : n.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d }); };
