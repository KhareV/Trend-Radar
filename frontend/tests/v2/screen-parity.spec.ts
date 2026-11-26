import { expect, test } from "@playwright/test";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { createResolver } from "@/lib/v2/resolver";
import { loadSnapshot } from "@/lib/v2/snapshot";
import { privateSnapshotTransport } from "@/lib/v2/snapshotServer";
import { evaluateScreen, validateScreen } from "@/lib/v2/screenAst";
import { canonical } from "@/lib/v2/validation";

const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
test("the same 601-row pinned screen matches backend API, live, cache and private snapshot", async () => {
  const root = await mkdtemp(join(tmpdir(), "tr-p08-parity-"));
  try {
    execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_screen_fixture.py", root], { encoding: "utf8", env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
    const fixture = JSON.parse(await readFile(join(root, "comparison.json"), "utf8"));
    const screen = validateScreen(fixture.screen);
    const values = new Map<string, string>();
    const storage = { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value); }, removeItem: (key: string) => { values.delete(key); } };
    const live = await createResolver({ fixtureMode: true, storage, fetcher: (async () => response(fixture.leaderboard)) as typeof fetch }).resolveLeaderboard();
    expect(live.mode).toBe("LIVE"); expect(live.generation!.envelope.data.items).toHaveLength(601);
    const cached = await createResolver({ fixtureMode: true, storage, fetcher: (async () => response({}, 500)) as typeof fetch }).resolveLeaderboard();
    expect(cached.mode).toBe("STALE_CACHE");
    const snapshot = await loadSnapshot(privateSnapshotTransport(join(root, "snapshot")));
    const results = await Promise.all([live.generation!, cached.generation!, snapshot].map(generation => evaluateScreen(generation, screen)));
    for (const result of results) {
      expect(result.rule_hash).toBe(fixture.api.data.rule_hash);
      expect(result.total).toBe(fixture.api.data.total);
      expect(result.eligible).toBe(601);
      expect([result.excluded, result.unknown]).toEqual([fixture.api.data.excluded, fixture.api.data.unknown]);
      expect(result.items.map(row => row.item.listing_id)).toEqual(fixture.api.data.items.map((row: { item: { listing_id: string } }) => row.item.listing_id));
      expect(canonical(result.items)).toBe(canonical(fixture.api.data.items));
    }
  } finally { await rm(root, { recursive: true, force: true }); }
});
