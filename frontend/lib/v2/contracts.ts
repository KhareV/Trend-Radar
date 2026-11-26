/** P05 synthetic serving contract. v1 consumers retain their existing client. */
export const SCHEMA_VERSION = "P05_V1" as const;
export const CACHE_KEY = "trendradar.serving.P05_V1.complete.v1";
export const RIGHTS_KEY = "trendradar.serving.P05_V1.rights-revoked.v1";
export const MAX_CACHE_BYTES = 2_000_000;
/** SYNTHETIC_ONLY is the accepted default. OWNER_PERSONAL_LOCAL is the owner's own saved scan on the owner's own machine (personal workstation only; never published). */
export const RIGHTS_MODES: readonly string[] = ["SYNTHETIC_ONLY", "OWNER_PERSONAL_LOCAL"];
export type RightsMode = "SYNTHETIC_ONLY" | "OWNER_PERSONAL_LOCAL";

export interface ServingItem {
  listing_id: string;
  ticker: string;
  rights_mode: RightsMode;
  name?: string | null;
  sector?: string | null;
  last_price?: number | null;
  rs_rank?: number | null;
  composite_score?: number | null;
  trend_template_pass?: boolean | null;
  vcp_detected?: boolean | null;
  chart?: ChartBar[] | null;
}
export interface ChartBar { session_date: string; open?: number | null; high?: number | null; low?: number | null; close?: number | null; volume?: number | null }
export type SortField = "composite_score" | "rs_rank" | "last_price" | "ticker" | "sector";
export interface LeaderboardParams {
  sector?: string;
  min_price?: number;
  min_rs?: number;
  trend_template?: boolean;
  vcp?: boolean;
  sort_by?: SortField;
  order?: "asc" | "desc";
  limit?: number;
}
export interface Quality {
  expected_count: number;
  accounted_count: number;
  eligible_count: number;
}
export interface ApiEnvelope<T> {
  schema_version: typeof SCHEMA_VERSION;
  scan_run_id: string;
  universe_revision_id: string;
  as_of_session_date: string;
  published_at: string;
  method_version: string;
  provider_vintages: Record<string, string>;
  manifest_sha256: string;
  rights_mode: RightsMode;
  source: "LIVE";
  quality: Quality;
  data: T;
}
export interface Page {
  items: ServingItem[];
  total_count: number;
  limit: number;
  next_cursor: string | null;
  order: string;
}
export type ResolverMode = "LIVE" | "STALE_CACHE" | "STATIC_SNAPSHOT" | "PARTIAL" | "NO_DATA" | "RIGHTS_BLOCKED";
export interface CompleteGeneration {
  envelope: ApiEnvelope<Page>;
  stocks: Record<string, ApiEnvelope<ServingItem>>;
  source_fetched_at: string;
  manifest_verified: boolean;
}
export interface ResolverResult {
  mode: ResolverMode;
  generation: CompleteGeneration | null;
  as_of: string | null;
  source_fetched_at: string | null;
  manifest_verified: boolean;
  quality_reasons: string[];
  scan_run_id: string | null;
}
export type SnapshotTransport = (relativePath: string) => Promise<string>;
