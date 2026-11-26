"use client";

import { useEffect, useMemo, useState } from "react";
import { Star, Inbox } from "lucide-react";
import { fetchLeaderboard } from "@/lib/api";
import type { LeaderboardRow } from "@/lib/types";
import LeaderboardTable from "@/components/LeaderboardTable";
import { useWatchlist } from "@/lib/watchlist";
import { useOfflineStatus } from "@/lib/offline";
import Link from "next/link";

export default function WatchlistPage() {
  const { watchlist } = useWatchlist();
  const { offline }   = useOfflineStatus();
  const [rows, setRows]         = useState<LeaderboardRow[] | null>(null);
  const [sectors, setSectors]   = useState<string[]>([]);
  const [loading, setLoading]   = useState(true);
  const [error, setError]       = useState(false);
  const [retryKey, setRetryKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await fetchLeaderboard({ limit: 500 });
        if (cancelled) return;
        setRows(data);
        setSectors([...new Set(data.map((r) => r.sector).filter(Boolean) as string[])].sort());
      } catch {
        if (!cancelled) setError(true);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [retryKey]);

  const filtered = useMemo(() => {
    if (!rows) return [];
    return rows.filter((r) => watchlist.has(r.ticker));
  }, [rows, watchlist]);

  return (
    <div className="fade-up flex flex-col gap-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tightest text-text">
            <Star className="h-6 w-6 text-gold" />
            Watchlist
          </h1>
          <p className="mt-0.5 text-sm text-muted">
            Stocks you&apos;ve starred. Saved in your browser — not tied to any account.
          </p>
          {process.env.NEXT_PUBLIC_TR_V2_ENABLED === "1" && process.env.NEXT_PUBLIC_TR_V2_MONITOR === "1" && <p className="mt-1 text-sm"><Link href="/monitor" className="inline-flex min-h-11 items-center text-accent underline">Monitor these stocks: thesis, rules, alerts and what changed</Link></p>}
        </div>
      </div>

      {loading ? (
        <div role="status" aria-live="polite" className="flex h-64 items-center justify-center rounded-xl border border-border bg-surface">
          <p className="text-sm text-muted">Loading watchlist evidence…</p>
        </div>
      ) : error ? (
        <div role="alert" className="flex min-h-64 flex-col items-center justify-center gap-2 rounded-xl border border-border bg-surface p-4 text-center">
          <p className="font-medium text-text">Couldn&apos;t load leaderboard</p>
          <p className="max-w-sm text-sm text-muted">
            {offline
              ? "The current source is unavailable. Saved tickers remain in this browser; their evidence cannot be shown."
              : "Check the data source and retry. Saved tickers remain in this browser."}
          </p>
          <button type="button" onClick={() => { setLoading(true); setError(false); setRetryKey(key => key + 1); }} className="min-h-11 rounded border border-border px-4 text-text">Retry watchlist data</button>
        </div>
      ) : filtered.length === 0 ? (
        <div className="flex h-64 flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-border bg-surface/50 text-center">
          <span className="flex h-12 w-12 items-center justify-center rounded-full border border-border bg-surface text-muted">
            <Inbox className="h-5 w-5" />
          </span>
          <div>
            <p className="font-medium text-text">{watchlist.size ? "Saved listings are unavailable in these returned rows" : "Nothing on your watchlist yet"}</p>
            <p className="mt-1 max-w-sm text-sm text-muted">
              {watchlist.size ? `${watchlist.size} saved ticker${watchlist.size === 1 ? "" : "s"} remain in this browser. ${process.env.NEXT_PUBLIC_TR_UNIFIED === "1" ? "Scores appear for stocks in your saved scan." : "The legacy response may be limited or missing; no score is inferred."}` : "Star stocks on the leaderboard or any stock detail page — they'll show up here."}
            </p>
            {watchlist.size > 0 && <p className="mt-2 break-words font-mono text-xs text-text-dim">{[...watchlist].slice(0, 20).join(" · ")}</p>}
          </div>
        </div>
      ) : (
        <LeaderboardTable rows={filtered} sectors={sectors} />
      )}
    </div>
  );
}
