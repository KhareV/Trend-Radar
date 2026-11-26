/** Durable, cross-tab-safe persistence for the local monitoring state.
 *
 *  - Every edit is read-modify-write on the FRESHEST stored copy, verified by reading it back, so two tabs editing one watchlist cannot silently overwrite each other.
 *  - A quota or storage failure never loses the edit: it stays in memory, is flagged `unsaved`, and can be exported.
 *  - A pre-P14 list is migrated once, with a verbatim backup; corrupt data is moved aside (never deleted) and reported; a NEWER schema is opened read-only.
 */
import { emptyState, migrateLegacy, ops, parseState } from "./state";
import { LOCAL_SCHEMA, type LoadStatus, type LocalState, type Result, type StorageLike, type StoreError } from "./types";

export const LOCAL_KEY = "trendradar.monitor.v2";
export const LEGACY_KEY = "trendradar.watchlist.v1";
const BACKUP_PREFIX = `${LOCAL_KEY}.backup.`;
const KEEP_BACKUPS = 3;
const MAX_IMPORT_BYTES = 1_000_000;

export interface Snapshot { state: LocalState; status: LoadStatus; unsaved: boolean; error: StoreError | null; backups: string[]; readOnly: boolean }

const isQuota = (error: unknown): boolean => error instanceof Error && (error.name === "QuotaExceededError" || error.name === "NS_ERROR_DOM_QUOTA_REACHED" || (error as { code?: number }).code === 22 || (error as { code?: number }).code === 1014);

export class MonitorStore {
  private snap: Snapshot;
  private listeners = new Set<() => void>();
  constructor(private storage: StorageLike | null, private now: () => string = () => new Date().toISOString()) {
    this.snap = { state: emptyState(this.now()), status: "EMPTY", unsaved: false, error: null, backups: [], readOnly: false };
    this.load();
  }

  getSnapshot = (): Snapshot => this.snap;
  subscribe = (fn: () => void): (() => void) => { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; };
  private emit(next: Partial<Snapshot>): void { this.snap = { ...this.snap, ...next }; this.listeners.forEach(fn => fn()); }

  private read(): string | null { try { return this.storage?.getItem(LOCAL_KEY) ?? null; } catch { return null; } }
  private backupKeys(): string[] {
    const keys: string[] = [];
    try { for (let i = 0; i < (this.storage?.length ?? 0); i += 1) { const k = this.storage!.key(i); if (k && k.startsWith(BACKUP_PREFIX)) keys.push(k); } } catch { /* storage unreadable */ }
    return keys.sort();
  }
  private backup(raw: string, why: string): string | null {
    const key = `${BACKUP_PREFIX}${this.now()}.${why}`;
    try {
      this.storage!.setItem(key, raw);
      for (const old of this.backupKeys().slice(0, -KEEP_BACKUPS)) this.storage!.removeItem(old);       // only OUR OWN backups are ever pruned
      return key;
    } catch { return null; }
  }

  /** (Re)read storage. Safe to call on a `storage` event from another tab. */
  load(): void {
    if (!this.storage) { this.emit({ state: emptyState(this.now()), status: "EMPTY", error: "STORAGE_UNAVAILABLE", unsaved: true }); return; }
    const raw = this.read();
    const backups = this.backupKeys();
    if (raw === null) {
      let legacy: string | null = null;
      try { legacy = this.storage.getItem(LEGACY_KEY); } catch { legacy = null; }
      const migrated = legacy === null ? null : migrateLegacy(legacy, this.now());
      if (migrated && legacy !== null) {
        this.backup(legacy, "legacy-v1");                                                               // verbatim, before anything else is written
        this.emit({ state: migrated, status: "MIGRATED", backups: this.backupKeys(), readOnly: false });
        this.persist(migrated);
        return;
      }
      const fresh = emptyState(this.now());
      this.emit({ state: fresh, status: "EMPTY", backups, readOnly: false });
      this.persist(fresh);
      return;
    }
    const parsed = parseState(raw);
    if ("state" in parsed) {
      this.emit({ state: parsed.state, status: this.snap.status === "MIGRATED" || this.snap.status === "RECOVERED_FROM_CORRUPTION" ? this.snap.status : "OK", backups, readOnly: false, error: this.snap.unsaved ? this.snap.error : null });
      this.adoptLegacyAdditions();
      return;
    }
    if (parsed.error === "NEWER") {
      this.emit({ state: this.snap.state, status: "INCOMPATIBLE_NEWER_VERSION", readOnly: true, error: "READ_ONLY_INCOMPATIBLE", backups });
      return;                                                                                          // never overwrite data a newer version wrote
    }
    const aside = this.backup(raw, "corrupt");
    const fresh = emptyState(this.now());
    this.emit({ state: fresh, status: "RECOVERED_FROM_CORRUPTION", backups: this.backupKeys(), readOnly: false, error: aside ? null : "STORAGE_UNAVAILABLE" });
    if (aside) this.persist(fresh);
  }

  private persist(next: LocalState): Result {
    const text = JSON.stringify(next);
    const attempt = (): Result => { try { this.storage!.setItem(LOCAL_KEY, text); return { ok: true, value: undefined }; } catch (error) { return { ok: false, error: isQuota(error) ? "QUOTA_EXCEEDED" : "STORAGE_UNAVAILABLE" }; } };
    let result = attempt();
    if (!result.ok && result.error === "QUOTA_EXCEEDED") {
      for (const old of this.backupKeys().slice(0, -1)) { try { this.storage!.removeItem(old); } catch { /* ignore */ } }            // free OUR backups, keep the newest, retry once
      result = attempt();
    }
    if (result.ok) {
      this.mirrorLegacy(next);
      this.emit({ unsaved: false, error: this.snap.readOnly ? this.snap.error : null });
    } else this.emit({ unsaved: true, error: result.error });
    return result;
  }
  /** A stock starred by the previous build (after a rollback, or by a stale tab) lands in the default list as an UNRESOLVED entry. Only additions are adopted: never lose a watched stock. */
  private adoptLegacyAdditions(): void {
    let raw: string | null = null;
    try { raw = this.storage?.getItem(LEGACY_KEY) ?? null; } catch { raw = null; }
    if (raw === null) return;
    let incoming: unknown;
    try { incoming = JSON.parse(raw); } catch { return; }
    if (!Array.isArray(incoming)) return;
    const state = this.snap.state, have = new Set(state.lists[state.default_list].entries.map(e => e.ticker));
    const added = [...new Set(incoming.filter((t): t is string => typeof t === "string" && t.length > 0 && t.length <= 64 && !have.has(t)))];
    if (added.length === 0 || this.snap.readOnly) return;
    this.mutate((s, now) => added.reduce((acc, ticker) => { try { return ops.addEntry(acc.default_list, { ticker })(acc, now); } catch { return acc; } }, s));
  }

  /** Keep the pre-P14 key current so the previous build (and a rollback) still sees the default list. */
  private mirrorLegacy(state: LocalState): void {
    try { this.storage!.setItem(LEGACY_KEY, JSON.stringify(state.lists[state.default_list].entries.map(e => e.ticker))); } catch { /* best effort */ }
  }

  /** Apply an edit to the freshest stored state; verify by reading back; retry if another tab won the race. */
  mutate(op: (s: LocalState, now: string) => LocalState): Result<LocalState> {
    if (this.snap.readOnly) return { ok: false, error: "READ_ONLY_INCOMPATIBLE" };
    for (let attempt = 0; attempt < 4; attempt += 1) {
      const stored = this.storage ? this.read() : null;
      const base = stored ? parseState(stored) : null;
      // An edit that could not be saved earlier is NEWER than what is stored: build on it, never discard it.
      const current = base && "state" in base && !(this.snap.unsaved && this.snap.state.rev > base.state.rev) ? base.state : this.snap.state;
      let next: LocalState;
      try { next = op(current, this.now()); } catch (error) { return { ok: false, error: "INVALID", detail: error instanceof Error ? error.message : "INVALID" }; }
      next = { ...next, rev: current.rev + 1, nonce: `${current.rev + 1}-${Math.random().toString(36).slice(2, 10)}`, updated_at: this.now() };
      if (!this.storage) { this.emit({ state: next, unsaved: true, error: "STORAGE_UNAVAILABLE" }); return { ok: false, error: "STORAGE_UNAVAILABLE" }; }
      const written = this.persist(next);
      if (!written.ok) { this.emit({ state: next }); return written; }                                // kept in memory, flagged unsaved, never dropped
      const back = this.read();
      const check = back ? parseState(back) : null;
      if (check && "state" in check && check.state.nonce === next.nonce) { this.emit({ state: next }); return { ok: true, value: next }; }
    }
    this.load();
    return { ok: false, error: "CONFLICT" };
  }

  // ---- backup / recovery under the user's control ----------------------------------------------------------------------------------
  /** The workspace key is a bearer credential for server-held rules, alerts and consent: it is never written to a backup file. */
  exportJson(): string { return JSON.stringify({ ...this.snap.state, workspace_key: "redacted-".padEnd(48, "-") }, null, 2); }
  /** A restorable copy of the CURRENT state, taken before anything replaces it. */
  safetyBackup(): string | null { return this.storage ? this.backup(JSON.stringify(this.snap.state), "before-restore") : null; }
  importJson(raw: string): Result<LocalState> {
    if (raw.length > MAX_IMPORT_BYTES) return { ok: false, error: "INVALID", detail: "TOO_LARGE" };
    const parsed = parseState(raw);
    if (!("state" in parsed)) return { ok: false, error: "INVALID", detail: parsed.error };
    this.safetyBackup();
    return this.mutate((current, now) => ({ ...parsed.state, workspace_key: current.workspace_key, updated_at: now, settings: { ...parsed.state.settings, evaluator_consent: false } }));      // consent is never imported
  }
  restoreBackup(key: string): Result<LocalState> {
    if (!key.startsWith(BACKUP_PREFIX)) return { ok: false, error: "INVALID" };
    let raw: string | null = null;
    try { raw = this.storage?.getItem(key) ?? null; } catch { raw = null; }
    if (raw === null) return { ok: false, error: "INVALID", detail: "NO_SUCH_BACKUP" };
    const direct = parseState(raw);
    const state = "state" in direct ? direct.state : migrateLegacy(raw, this.now());
    if (!state) return { ok: false, error: "INVALID", detail: "UNREADABLE_BACKUP" };
    this.safetyBackup();
    return this.mutate((current, now) => ({ ...state, workspace_key: current.workspace_key, updated_at: now, settings: { ...state.settings, evaluator_consent: false } }));
  }
  /** Erase everything this browser holds for monitoring (the server-side workspace is erased separately). */
  eraseLocal(): void {
    try {
      this.storage?.removeItem(LOCAL_KEY);
      for (const key of this.backupKeys()) this.storage?.removeItem(key);
    } catch { /* ignore */ }
    this.emit({ state: emptyState(this.now()), status: "EMPTY", backups: [], unsaved: false, error: null, readOnly: false });
    this.persist(this.snap.state);
  }
  edit = ops;
}

let singleton: MonitorStore | null = null;
export function browserStore(): MonitorStore {
  if (!singleton) {
    let storage: StorageLike | null = null;
    try { storage = typeof window === "undefined" ? null : window.localStorage; } catch { storage = null; }
    singleton = new MonitorStore(storage);
    if (typeof window !== "undefined") window.addEventListener("storage", event => { if (event.key === LOCAL_KEY || event.key === LEGACY_KEY || event.key === null) singleton?.load(); });
  }
  return singleton;
}
export { LOCAL_SCHEMA };
