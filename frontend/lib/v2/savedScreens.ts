/** Local-only P08 screen definitions. No market rows or private account data are stored. */
import { canonical } from "./validation";
import { DEFAULT_SCREEN, validateScreen, type ScreenAST, type ScreenNode } from "./screenAst";

export const SAVED_KEY = "trendradar.screens.P08_V2.local";
export const LEGACY_BACKUP_KEY = `${SAVED_KEY}.legacy-backup`;
/** Exact bytes of a stored library this build could not fully validate; never overwritten silently. */
export const UNREADABLE_BACKUP_KEY = `${SAVED_KEY}.unreadable-backup`;
const MAX_LIBRARY_BYTES = 200_000, MAX_RECORDS = 50, MAX_SHARE_CHARS = 2048;
export interface SavedScreen { id: string; name: string; screen: ScreenAST; created_at: string; updated_at: string }
export interface ScreenLibrary { records: SavedScreen[]; warnings: string[]; persisted: boolean }
export interface StorageLike { getItem(key: string): string | null; setItem(key: string, value: string): void }

const MAX_BACKUP_SLOTS = 5;
/** Keep exact bytes under `key`, rotating to `key.2`..`key.5`. Never overwrites a different backup; throws if full. */
function keepBackup(storage: StorageLike, key: string, bytes: string): void {
  for (let slot = 1; slot <= MAX_BACKUP_SLOTS; slot++) {
    const name = slot === 1 ? key : `${key}.${slot}`, existing = storage.getItem(name);
    if (existing === bytes) return;
    if (existing === null) { storage.setItem(name, bytes); return; }
  }
  throw new Error("All backup slots hold different earlier libraries; resolve them before saving");
}
function codePointCompare(a: string, b: string): number { return a < b ? -1 : a > b ? 1 : 0; }
function object(value: unknown): Record<string, unknown> { if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Invalid saved screen file"); return value as Record<string, unknown>; }
function exact(value: Record<string, unknown>, names: string[]): void { if (Object.keys(value).some(key => !names.includes(key))) throw new Error("Unsupported saved screen property"); }
function title(raw: unknown): string { if (typeof raw !== "string" || !raw.trim() || raw.length > 80 || /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]/.test(raw) || new TextDecoder().decode(new TextEncoder().encode(raw)) !== raw) throw new Error("Invalid screen name"); return raw.trim(); }
function stamp(raw: unknown): string { if (typeof raw !== "string" || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z$/.test(raw) || !Number.isFinite(Date.parse(raw))) throw new Error("Invalid screen timestamp"); return raw; }
function record(raw: unknown): SavedScreen {
  const row = object(raw); exact(row, ["id", "name", "screen", "created_at", "updated_at"]);
  if (typeof row.id !== "string" || !/^[A-Za-z0-9_-]{8,80}$/.test(row.id)) throw new Error("Invalid screen ID");
  return { id: row.id, name: title(row.name), screen: validateScreen(row.screen), created_at: stamp(row.created_at), updated_at: stamp(row.updated_at) };
}
function records(raw: unknown): SavedScreen[] {
  const value = object(raw); exact(value, ["schema_version", "records"]);
  if (value.schema_version !== "P08_SAVED_V2" || !Array.isArray(value.records) || value.records.length > MAX_RECORDS) throw new Error("Unsupported saved screen schema");
  const result = value.records.map(record);
  if (new Set(result.map(item => item.id)).size !== result.length) throw new Error("Duplicate saved screen IDs");
  return result.sort((a, b) => codePointCompare(a.created_at, b.created_at) || codePointCompare(a.id, b.id));
}
export function serializeScreens(items: SavedScreen[]): string {
  const checked = records({ schema_version: "P08_SAVED_V2", records: items });
  const result = canonical({ schema_version: "P08_SAVED_V2", records: checked });
  if (new TextEncoder().encode(result).byteLength > MAX_LIBRARY_BYTES) throw new Error("Saved screen library too large");
  return result;
}
export function legacyQueryToScreen(query: string): { screen: ScreenAST; warnings: string[] } {
  if (query.length > 4096) throw new Error("Legacy query too long");
  const params = new URLSearchParams(query.startsWith("?") ? query.slice(1) : query);
  const supported = new Set(["sector", "min_price", "min_rs", "trend_template", "vcp", "sort_by", "order"]);
  const warnings = [...new Set([...params.keys()].filter(key => !supported.has(key)).map(key => `Unsupported legacy filter omitted: ${key}`))];
  const children: ScreenNode[] = [];
  for (const key of ["sector", "min_price", "min_rs", "trend_template", "vcp"]) {
    const values = params.getAll(key);
    if (values.length > 1) throw new Error("Duplicate legacy filter");
    if (!values.length || values[0] === "") continue;
    if (key === "sector") children.push({ kind: "predicate", field: "sector", op: "eq", value: values[0] });
    else if (key === "min_price" || key === "min_rs") {
      if (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(values[0])) throw new Error("Invalid legacy numeric filter");
      const amount = Number(values[0]); if (!Number.isFinite(amount)) throw new Error("Invalid legacy numeric filter");
      children.push({ kind: "predicate", field: key === "min_price" ? "last_price" : "rs_rank", op: "gte", value: amount });
    } else {
      if (values[0] !== "true" && values[0] !== "false") throw new Error("Invalid legacy boolean filter");
      children.push({ kind: "predicate", field: key === "vcp" ? "vcp_detected" : "trend_template_pass", op: "eq", value: values[0] === "true" });
    }
  }
  const sortBy = params.get("sort_by") ?? "composite_score", direction = params.get("order") ?? "desc";
  if (params.getAll("sort_by").length > 1 || params.getAll("order").length > 1 || !["composite_score", "last_price", "rs_rank", "ticker", "sector"].includes(sortBy) || !["asc", "desc"].includes(direction)) throw new Error("Unsupported legacy sort");
  const screen = validateScreen({ ...DEFAULT_SCREEN, root: { kind: "group", op: "and", children: children.length ? children : [{ kind: "predicate", field: "listing_id", op: "is_valid" }] }, sort: [{ field: sortBy, direction }] });
  return { screen, warnings };
}
function migrated(raw: unknown): { records: SavedScreen[]; warnings: string[] } {
  const value = object(raw);
  if (value.schema_version === "P08_SAVED_V2") return { records: records(value), warnings: [] };
  if (value.schema_version !== "P08_SAVED_V1" || !Array.isArray(value.records) || value.records.length > MAX_RECORDS) throw new Error("Unsupported saved screen schema");
  const warnings = ["Legacy query screens were migrated locally; review omitted unsupported filters before use."];
  const converted = value.records.map(rawItem => {
    const item = object(rawItem); exact(item, ["id", "name", "query", "created_at", "updated_at"]);
    if (typeof item.query !== "string") throw new Error("Invalid legacy saved query");
    const result = legacyQueryToScreen(item.query); warnings.push(...result.warnings);
    return record({ id: item.id, name: item.name, screen: result.screen, created_at: item.created_at, updated_at: item.updated_at });
  });
  return { records: records({ schema_version: "P08_SAVED_V2", records: converted }), warnings };
}
export function readScreens(storage: StorageLike | null): ScreenLibrary {
  if (!storage) return { records: [], warnings: ["Browser storage is unavailable; screens remain in this tab only."], persisted: false };
  try {
    const raw = storage.getItem(SAVED_KEY);
    if (!raw) return { records: [], warnings: [], persisted: true };
    if (new TextEncoder().encode(raw).byteLength > MAX_LIBRARY_BYTES) throw new Error("Saved screen library too large");
    const result = migrated(JSON.parse(raw));
    return { records: result.records, warnings: result.warnings, persisted: JSON.parse(raw).schema_version === "P08_SAVED_V2" };
  } catch (error) { return { records: [], warnings: [error instanceof Error ? error.message : "Saved screens could not be read; original storage was preserved."], persisted: false }; }
}
export function persistScreens(storage: StorageLike | null, items: SavedScreen[], priorWarnings: string[] = []): ScreenLibrary {
  const checked = records({ schema_version: "P08_SAVED_V2", records: items });
  const payload = serializeScreens(checked);
  try {
    if (!storage) throw new Error("Browser storage unavailable");
    const original = storage.getItem(SAVED_KEY);
    const warnings = [...priorWarnings];
    if (original && original !== payload) {
      let kind: "V1" | "V2" | "UNREADABLE" = "UNREADABLE";
      try {
        const parsed: unknown = JSON.parse(original);
        const version = object(parsed).schema_version;
        migrated(parsed); // a library that is not fully valid must not be silently replaced
        if (version === "P08_SAVED_V1") kind = "V1"; else if (version === "P08_SAVED_V2") kind = "V2";
      } catch { kind = "UNREADABLE"; }
      if (kind === "V1") {
        // Keep the exact legacy bytes before committing an irreversible schema
        // change, including edits made after an earlier restore. A failed
        // backup write leaves the original key untouched.
        keepBackup(storage, LEGACY_BACKUP_KEY, original);
      } else if (kind === "UNREADABLE") {
        // Future schema, partly invalid or corrupt: keep the exact bytes.
        keepBackup(storage, UNREADABLE_BACKUP_KEY, original);
        warnings.push(`The stored library could not be fully validated; its exact bytes were kept under ${UNREADABLE_BACKUP_KEY}*.`);
      }
    }
    storage.setItem(SAVED_KEY, payload);
    return { records: checked, warnings, persisted: true };
  }
  catch { return { records: checked, warnings: [...priorWarnings, "Saved changes remain in this tab; the stored library was left untouched (storage failed, was full, or an unreadable-library backup needs resolving)."], persisted: false }; }
}
export function hasLegacyBackup(storage: StorageLike | null): boolean {
  try { return Boolean(storage?.getItem(LEGACY_BACKUP_KEY)); } catch { return false; }
}
export function restoreLegacyScreens(storage: StorageLike | null): ScreenLibrary {
  if (!storage) throw new Error("Browser storage unavailable");
  const backup = storage.getItem(LEGACY_BACKUP_KEY);
  if (!backup || JSON.parse(backup).schema_version !== "P08_SAVED_V1") throw new Error("No valid legacy backup");
  migrated(JSON.parse(backup));
  const current = storage.getItem(SAVED_KEY);
  // Work saved after migration must survive a rollback.
  if (current !== null && current !== backup) keepBackup(storage, `${SAVED_KEY}.pre-restore-backup`, current);
  storage.setItem(SAVED_KEY, backup);
  return readScreens(storage);
}
export function saveScreen(library: ScreenLibrary, name: string, raw: unknown, now = new Date().toISOString()): ScreenLibrary {
  if (library.records.length >= MAX_RECORDS) throw new Error("Saved screen limit reached");
  const id = globalThis.crypto.randomUUID().replaceAll("-", "");
  const item = record({ id, name, screen: validateScreen(raw), created_at: now, updated_at: now });
  return { ...library, records: [...library.records, item] };
}
export function renameScreen(library: ScreenLibrary, id: string, name: string, now = new Date().toISOString()): ScreenLibrary {
  if (!library.records.some(item => item.id === id)) throw new Error("Saved screen not found");
  return { ...library, records: library.records.map(item => item.id === id ? { ...item, name: title(name), updated_at: stamp(now) } : item) };
}
export function duplicateScreen(library: ScreenLibrary, id: string, now = new Date().toISOString()): ScreenLibrary {
  const item = library.records.find(value => value.id === id); if (!item) throw new Error("Saved screen not found");
  return saveScreen(library, `${item.name} copy`, item.screen, now);
}
export function deleteScreen(library: ScreenLibrary, id: string): ScreenLibrary { return { ...library, records: library.records.filter(item => item.id !== id) }; }
export function importScreens(raw: string): { records: SavedScreen[]; warnings: string[] } {
  if (new TextEncoder().encode(raw).byteLength > MAX_LIBRARY_BYTES) throw new Error("Imported screens too large");
  return migrated(JSON.parse(raw));
}
/** Imports only ever add definitions: existing records are never removed, and an ID collision gets a fresh ID. */
export function mergeImported(library: ScreenLibrary, incoming: SavedScreen[], now = new Date().toISOString()): ScreenLibrary {
  if (library.records.length + incoming.length > MAX_RECORDS) throw new Error("Saved screen limit reached; nothing was imported");
  const used = new Set(library.records.map(item => item.id)), names = new Set(library.records.map(item => item.name));
  const added = incoming.map(item => {
    let id = item.id, name = item.name;
    if (used.has(id)) id = globalThis.crypto.randomUUID().replaceAll("-", "");
    if (names.has(name)) name = `${Array.from(name).slice(0, 60).join("")} (imported)`;
    used.add(id); names.add(name);
    return record({ ...item, id, name, updated_at: id === item.id ? item.updated_at : stamp(now) });
  });
  return { ...library, records: records({ schema_version: "P08_SAVED_V2", records: [...library.records, ...added] }) };
}
export function exportScreens(library: ScreenLibrary): string { return serializeScreens(library.records); }
function base64url(raw: Uint8Array): string { let text = ""; for (const byte of raw) text += String.fromCharCode(byte); return btoa(text).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, ""); }
export function encodeShare(raw: unknown): string {
  const screen = validateScreen(raw), encoded = base64url(new TextEncoder().encode(canonical(screen)));
  if (encoded.length > MAX_SHARE_CHARS) throw new Error("Screen is too large to share by URL");
  return encoded;
}
export function decodeShare(encoded: string): ScreenAST {
  if (!/^[A-Za-z0-9_-]+$/.test(encoded) || encoded.length > MAX_SHARE_CHARS) throw new Error("Invalid screen share link");
  try { const padded = encoded.replaceAll("-", "+").replaceAll("_", "/"); const bytes = Uint8Array.from(atob(padded + "=".repeat((4 - padded.length % 4) % 4)), char => char.charCodeAt(0)); return validateScreen(JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes))); }
  catch { throw new Error("Invalid or incompatible screen share link"); }
}
