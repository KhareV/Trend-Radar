"use client";

import { useSyncExternalStore } from "react";
import { browserStore } from "./monitor/store";

/**
 * The original star-button API, now a thin facade over the versioned local-first store (lib/monitor). The default list is mirrored to the legacy
 * `trendradar.watchlist.v1` key on every write, so the previous build still reads it and a rollback loses nothing.
 */
const SERVER_SET = new Set<string>();
let cachedRev = -1, cachedSet = new Set<string>();

function tickers(): Set<string> {
  const { state } = browserStore().getSnapshot();
  if (state.rev !== cachedRev) {
    cachedRev = state.rev;
    cachedSet = new Set(state.lists[state.default_list].entries.map(e => e.ticker));
  }
  return cachedSet;
}

export function useWatchlist() {
  const set = useSyncExternalStore(browserStore().subscribe, tickers, () => SERVER_SET);
  const store = browserStore();

  /** `listingId` is passed where the caller really knows it (an identity-resolved row); a bare ticker stays UNRESOLVED. */
  function toggle(ticker: string, listingId?: string | null) {
    store.mutate((s, now) => {
      const list = s.lists[s.default_list];
      const present = list.entries.some(e => e.ticker === ticker || (listingId && e.listing_id === listingId));
      const found = list.entries.find(e => e.ticker === ticker || (listingId && e.listing_id === listingId));
      return present && found ? ops().removeEntry(list.id, found.ticker, found.listing_id)(s, now)
                     : ops().addEntry(list.id, { ticker, listing_id: listingId ?? null })(s, now);
    });
  }
  function has(ticker: string) { return set.has(ticker); }
  return { watchlist: set, toggle, has, size: set.size };
}
function ops() { return browserStore().edit; }

/** Client-only; empty during SSR. */
export function getWatchlistTickers(): string[] {
  return typeof window === "undefined" ? [] : [...tickers()];
}
