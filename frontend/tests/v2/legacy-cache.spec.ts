import { expect, test } from "@playwright/test";

test("v1 never caches a limited live array as complete and invalidates the legacy key", async () => {
  const oldWindow = Object.getOwnPropertyDescriptor(globalThis, "window");
  const oldFetch = globalThis.fetch;
  const values = new Map<string, string>([["trendradar.cache.v1.leaderboard", JSON.stringify({ t: Date.now(), v: [{ ticker: "UNPROVEN" }] })]]);
  const localStorage = { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value); }, removeItem: (key: string) => { values.delete(key); } };
  Object.defineProperty(globalThis, "window", { configurable: true, value: { localStorage } });
  let online = true;
  const rows = [true, false, null].map((flag, i) => ({ ticker: `SYN-${i}`, sector: "Fixture", trend_template_pass: flag, vcp_detected: flag }));
  globalThis.fetch = (async input => {
    const url = String(input);
    if (url.includes("/api/leaderboard")) return new Response(JSON.stringify(online ? [rows[0]] : {}), { status: online ? 200 : 500 });
    if (url === "/data/leaderboard.json") return new Response(JSON.stringify(rows));
    return new Response("{}", { status: 404 });
  }) as typeof fetch;
  try {
    const api = await import("../../lib/api");
    const { clearSnapshotCache } = await import("../../lib/snapshot");
    clearSnapshotCache();
    expect(await api.fetchLeaderboard()).toHaveLength(1);
    expect(values.has("trendradar.cache.v1.leaderboard")).toBe(false);
    online = false;
    expect((await api.fetchLeaderboard({ trend_template: false, vcp: false, limit: 1000 })).map(row => row.ticker)).toEqual(["SYN-0", "SYN-1", "SYN-2"]);
    clearSnapshotCache();
  } finally {
    globalThis.fetch = oldFetch;
    if (oldWindow) Object.defineProperty(globalThis, "window", oldWindow); else Reflect.deleteProperty(globalThis, "window");
  }
});
