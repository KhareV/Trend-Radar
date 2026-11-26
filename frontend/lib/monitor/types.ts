/** Local-first monitoring state. Everything here lives ONLY in this browser unless a typed rule or a listing identifier is explicitly sent for evaluation. */
export const LOCAL_SCHEMA = "P14_LOCAL_V1";
export const HORIZONS = ["WEEKS_1_4", "MONTHS_1_3", "MONTHS_3_12", "OVER_12_MONTHS"] as const;
export const SOURCE_PREFERENCES = ["OFFICIAL_ONLY", "ANY_DISCLOSED"] as const;
export const EVIDENCE_KINDS = ["ALERT", "EVENT", "DOCUMENT", "GENERATION", "RELATIONSHIP", "OTHER"] as const;
export const LIMITS = { lists: 50, entries: 200, tags: 10, theses: 200, assertions: 10, assertionChars: 500, notesChars: 5000, evidence: 20, rules: 100, nameChars: 80, tagChars: 30 } as const;

export interface Entry { listing_id: string | null; ticker: string; identity: "RESOLVED" | "UNRESOLVED"; issuer_id: string | null; added_at: string }
export interface WatchList { id: string; name: string; tags: string[]; entries: Entry[]; created_at: string; updated_at: string }
export interface EvidenceRef { kind: (typeof EVIDENCE_KINDS)[number]; ref: string }
export interface Thesis {
  thesis_id: string; list_id: string; listing_id: string | null; ticker: string; assertions: string[]; horizon: (typeof HORIZONS)[number]; evidence_refs: EvidenceRef[];
  invalidation_rule_ids: string[]; source_preference: (typeof SOURCE_PREFERENCES)[number]; created_at: string; updated_at: string;
  method: { method_id: string | null; scan_run_id: string | null; captured_at: string }; notes: string;
}
/** The server-evaluable rule: typed data, identical to the backend DSL. It carries no thesis text. */
export type RuleJson = Record<string, unknown> & { rule_id: string; watchlist_id: string; listing_ids: string[]; condition: Record<string, unknown> };
export interface Settings { evaluator_consent: boolean; last_visit: string | null; last_evaluated_at: string | null }
export interface LocalState {
  schema_version: typeof LOCAL_SCHEMA; rev: number; nonce: string; updated_at: string; workspace_key: string;
  lists: Record<string, WatchList>; order: string[]; default_list: string; theses: Record<string, Thesis>; rules: Record<string, RuleJson>; settings: Settings;
}
export type LoadStatus = "OK" | "MIGRATED" | "EMPTY" | "RECOVERED_FROM_CORRUPTION" | "INCOMPATIBLE_NEWER_VERSION";
export interface StorageLike { getItem(key: string): string | null; setItem(key: string, value: string): void; removeItem(key: string): void; key(index: number): string | null; readonly length: number }
export type StoreError = "QUOTA_EXCEEDED" | "STORAGE_UNAVAILABLE" | "READ_ONLY_INCOMPATIBLE" | "CONFLICT" | "INVALID";
export type Result<T = void> = { ok: true; value: T } | { ok: false; error: StoreError; detail?: string };
