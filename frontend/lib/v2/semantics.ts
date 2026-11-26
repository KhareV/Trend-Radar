import type { LeaderboardParams, ServingItem } from "./contracts";

/** v2 false means explicit false (null is excluded). Null sorts last in both directions. */
export function applyLeaderboardParams(rows: ServingItem[], params: LeaderboardParams = {}): ServingItem[] {
  return selectLeaderboardRows(rows, params).slice(0, params.limit ?? 100);
}

/** Full deterministic selection for local pagination; display limits are applied by callers. */
export function selectLeaderboardRows(rows: ServingItem[], params: LeaderboardParams = {}): ServingItem[] {
  const { sector, min_price, min_rs, trend_template, vcp } = params;
  const field = params.sort_by ?? "composite_score";
  const direction = params.order === "asc" ? 1 : -1;
  const limit = params.limit ?? 100;
  if (!Number.isInteger(limit) || limit < 1 || limit > 1000) throw new Error("Invalid limit");
  if (!["composite_score", "rs_rank", "last_price", "ticker", "sector"].includes(field) || (params.order != null && !["asc", "desc"].includes(params.order))) throw new Error("Invalid sorting");
  if ([min_price, min_rs].some(value => value != null && !Number.isFinite(value))) throw new Error("Invalid threshold");
  return rows.filter(row =>
    (sector == null || row.sector === sector) &&
    (min_price == null || (row.last_price != null && row.last_price >= min_price)) &&
    (min_rs == null || (row.rs_rank != null && row.rs_rank >= min_rs)) &&
    (trend_template == null || row.trend_template_pass === trend_template) &&
    (vcp == null || row.vcp_detected === vcp)
  ).sort((a, b) => {
    const av = a[field], bv = b[field];
    const tie = compareText(a.listing_id, b.listing_id);
    if (av == null && bv == null) return tie;
    if (av == null) return 1;
    if (bv == null) return -1;
    const difference = typeof av === "string" && typeof bv === "string" ? compareText(av, bv) : Number(av) - Number(bv);
    return difference * direction || tie;
  });
}

/** Match Python/SQLite Unicode codepoint ordering, independent of browser locale. */
function compareText(a: string, b: string): number {
  const left = Array.from(a, value => value.codePointAt(0)!), right = Array.from(b, value => value.codePointAt(0)!);
  for (let i = 0; i < Math.min(left.length, right.length); i++) if (left[i] !== right[i]) return left[i] - right[i];
  return left.length - right.length;
}
