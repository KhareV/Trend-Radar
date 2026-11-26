"use client";

import { useEffect, useState, useMemo } from "react";
import { fetchLeaderboard } from "@/lib/api";
import type { LeaderboardRow } from "@/lib/types";
import { fmtNum } from "@/lib/format";
import Link from "next/link";
import clsx from "clsx";
import { TrendingUp, ChevronRight } from "lucide-react";
import V2SectorsClient from "./V2SectorsClient";

interface SectorStats {
  sector:         string;
  count:          number;
  avgScore:       number | null;
  ttPasses:       number;
  vcpCount:       number;
  avgPrice:       number | null;
  topStock:       { ticker: string; name: string | null; composite_score: number | null } | null;
}

function aggregate(rows: LeaderboardRow[]): SectorStats[] {
  const map = new Map<string, LeaderboardRow[]>();
  for (const r of rows) {
    const s = r.sector ?? "Unknown";
    if (!map.has(s)) map.set(s, []);
    map.get(s)!.push(r);
  }

  return [...map.entries()]
    .map(([sector, list]) => {
      const tt  = list.filter((r) => !!r.trend_template_pass).length;
      const vcp = list.filter((r) => !!r.vcp_detected).length;
      const scored = list.filter(r => r.composite_score != null);
      const priced = list.filter(r => r.last_price != null);
      const avg = scored.length ? scored.reduce((s, r) => s + r.composite_score!, 0) / scored.length : null;
      const avgPrice = priced.length ? priced.reduce((s, r) => s + r.last_price!, 0) / priced.length : null;
      const top = scored.reduce<LeaderboardRow | null>(
        (best, r) => (best == null || r.composite_score! > best.composite_score! ? r : best),
        null,
      );
      return {
        sector, count: list.length, avgScore: avg, ttPasses: tt, vcpCount: vcp,
        avgPrice,
        topStock: top
          ? { ticker: top.ticker, name: top.name, composite_score: top.composite_score }
          : null,
      };
    })
    .sort((a, b) => a.avgScore == null ? (b.avgScore == null ? a.sector.localeCompare(b.sector) : 1) : b.avgScore == null ? -1 : b.avgScore - a.avgScore || a.sector.localeCompare(b.sector));
}

function LegacySectorsPage() {
  const [rows, setRows] = useState<LeaderboardRow[] | null>(null);
  const [error, setError] = useState(false);
  const [retryKey, setRetryKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    fetchLeaderboard({ limit: 500 })
      .then((data) => { if (!cancelled) setRows(data); })
      .catch(() => { if (!cancelled) { setRows([]); setError(true); } });
    return () => { cancelled = true; };
  }, [retryKey]);

  const sectors = useMemo(() => aggregate(rows ?? []), [rows]);
  const loading = rows === null;

  return (
    <div className="fade-up flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tightest text-text">Sectors</h1>
        <p className="mt-1 text-sm text-muted">
          {process.env.NEXT_PUBLIC_TR_UNIFIED === "1" ? "Average scores and setup counts for each sector of your saved scan. These describe past price behaviour only." : "Descriptive metrics for returned legacy rows only. Full universe coverage is unverified."}
        </p>
      </div>

      {loading ? (
        <div className="flex h-64 items-center justify-center rounded-xl border border-border bg-surface">
          <p className="text-sm text-muted">Loading…</p>
        </div>
      ) : error ? (
        <div role="alert" className="rounded-xl border border-border bg-surface p-6 text-sm text-muted">Sector data is unavailable. <button type="button" className="ml-2 min-h-11 rounded border border-border px-3 text-text" onClick={() => { setRows(null); setError(false); setRetryKey(key => key + 1); }}>Retry</button></div>
      ) : sectors.length === 0 ? (
        <div className="flex h-64 items-center justify-center rounded-xl border border-border bg-surface">
          <p className="text-sm text-muted">No sector rows are available in the current source.</p>
        </div>
      ) : (
        <div className="min-w-0 max-w-full overflow-hidden rounded-xl border border-border bg-surface shadow-card">
          <div role="region" aria-label="Sectors table, scroll for more columns" tabIndex={0} className="relative w-full min-w-0 max-w-full overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border/60 text-left text-xs uppercase tracking-wider text-muted">
                  <th className="px-4 py-3">Sector</th>
                  <th className="px-4 py-3 text-right">Stocks</th>
                  <th className="px-4 py-3 text-right">Avg Score</th>
                  <th className="px-4 py-3 text-right">TT Pass</th>
                  <th className="hidden px-4 py-3 text-right sm:table-cell">VCP</th>
                  <th className="hidden px-4 py-3 lg:table-cell">Top stock</th>
                  <th className="px-4 py-3"><span className="sr-only">View the stocks in this sector</span></th>
                </tr>
              </thead>
              <tbody>
                {sectors.map((s) => (
                  <tr
                    key={s.sector}
                    className="border-b border-border/40 transition-colors last:border-0 hover:bg-surface-2/50"
                  >
                    <td className="px-4 py-3 font-medium text-text">{s.sector}</td>
                    <td className="px-4 py-3 text-right tabular-nums text-muted">{s.count}</td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      <span className={clsx(
                        "font-semibold",
                        s.avgScore == null ? "text-muted" : s.avgScore >= 60 ? "text-bull" : s.avgScore >= 45 ? "text-accent" : "text-warn"
                      )}>
                        {fmtNum(s.avgScore, 1)}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      <span className={clsx(
                        "rounded px-1.5 py-0.5 text-xs font-medium",
                        s.ttPasses > 0 ? "bg-bull/10 text-bull" : "text-muted"
                      )}>
                        {s.ttPasses}
                      </span>
                    </td>
                    <td className="hidden px-4 py-3 text-right tabular-nums sm:table-cell">
                      <span className={s.vcpCount > 0 ? "text-accent-2" : "text-muted"}>
                        {s.vcpCount}
                      </span>
                    </td>
                    <td className="hidden px-4 py-3 lg:table-cell">
                      {s.topStock ? (
                        <Link
                          href={`/stock/${encodeURIComponent(s.topStock.ticker)}`}
                          className="group/inline flex items-center gap-1.5 font-mono text-[13px] text-accent hover:underline"
                        >
                          <TrendingUp className="h-3.5 w-3.5" />
                          {s.topStock.ticker.replace(/\.NS$/, "")}
                          <span className="text-xs tabular-nums text-muted">
                            ({fmtNum(s.topStock.composite_score, 1)})
                          </span>
                        </Link>
                      ) : "—"}
                    </td>
                    <td className="px-4 py-3">
                      <Link
                        href={`/?sector=${encodeURIComponent(s.sector)}`}
                        className="inline-flex items-center gap-1 text-xs font-medium text-text-dim transition-colors hover:text-accent"
                      >
                        View stocks <ChevronRight className="h-3.5 w-3.5" />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

export default function SectorsPage() {
  return process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_UNIFIED !== "1" ? <V2SectorsClient /> : <LegacySectorsPage />;
}
