import { chromium, expect, test, type BrowserContext } from "@playwright/test";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { browserExecutable } from "../../playwright.runtime";

import { AXE_ROUTES, DEMO_ALLOWED, ENCODED_DATA_VARIANTS, LEGACY_ALLOWED, ROUTES_DEMO, Stack, cli, guard, lastRawError, noOverflowAndAxe, osListeners, portOpen, procs, rawFetch, rawGet, sha } from "./helpers";

const perf: Record<string, unknown> = {};
test.afterAll(() => {
  if (process.env.TR_PERSONAL_PERF_OUT) writeFileSync(process.env.TR_PERSONAL_PERF_OUT, JSON.stringify(perf, null, 1));
});

test.describe.serial("demo interface (v2 on an invented demo world)", () => {
  const s = new Stack("demo");
  test.beforeAll(async () => { const t0 = Date.now(); await s.start(); perf.demoColdStartSeconds = (Date.now() - t0) / 1000; });
  test.afterAll(() => { s.stop(); });

  test("the audited stack is healthy and loopback-only @phone", async () => {
    const st = s.status();
    expect(st).toMatchObject({ running: true, healthy: true, all_loopback: true, ui: "demo", copilot: "mock" });
    expect(st.listeners.sort()).toEqual([`127.0.0.1:${s.be}`, `127.0.0.1:${s.fe}`].sort());
    expect(osListeners([s.be, s.fe]).sort(), "the OS, not the launcher, sees only loopback sockets").toEqual([`127.0.0.1:${s.be}`, `127.0.0.1:${s.fe}`].sort());
    for (const port of [s.be, s.fe]) expect(await portOpen(port, "::1"), `::1:${port} must not answer`).toBe(false);
  });

  test("forged Host headers never reach pages, the snapshot or the API @phone", async () => {
    for (const host of ["evil.example.com", `evil.example.com:${s.fe}`, `127.0.0.1.evil.com:${s.fe}`, "localhost.evil.com", `127.0.0.1:${s.fe + 1}`]) {
      for (const p of ["/", "/data/status.json", "/api/v2/ops/health", "/research"]) expect(await rawGet(s.fe, p, host), `${host} ${p}`).toBe(403);
    }
    for (const host of [`127.0.0.1:${s.fe}`, `localhost:${s.fe}`]) expect(await rawGet(s.fe, "/", host), host).toBe(200);
    expect(await rawGet(s.fe, "/", `[::1]:${s.fe}`), "an IPv6 Host the server is not bound to is still a valid loopback name").toBeLessThan(500);
    // the backend itself, bypassing the frontend
    for (const host of ["evil.example.com", `evil.example.com:${s.be}`]) expect(await rawGet(s.be, "/api/v2/ops/health", host), `backend ${host}`).toBe(403);
    // a cross-site page cannot drive the API through the browser's proxy
    for (const origin of ["https://evil.example", "http://127.0.0.1.evil.com"]) expect(await rawGet(s.fe, "/api/v2/ops/health", undefined, { Origin: origin }), `Origin ${origin}`).toBe(403);
  });

  test("every route renders from loopback only, with no console error and no failed API call @phone", async ({ page }) => {
    const g = guard(page, s, DEMO_ALLOWED);
    for (const route of ROUTES_DEMO) {
      const response = await page.goto(`${s.url}${route}`, { waitUntil: "load" });
      expect(response?.status(), route).toBeLessThan(400);
      await expect(page.locator("h1, h2").first(), route).toBeVisible({ timeout: 30_000 });
      if (AXE_ROUTES.has(route)) await noOverflowAndAxe(page, `demo ${route}`);
    }
    for (const a of DEMO_ALLOWED.filter(x => x.required)) expect([...g.seen], `the allowance "${a.why}" must really fire, or be removed`).toContain(`${a.status} ${a.path.source}`);
    expect((await page.request.get(`${s.url}/event-studies`)).status(), "not integrated into the persistent workstation").toBe(404);
    g.expectClean();
  });

  test("the demo is labelled synthetic, the research lab holds its evaluated experiment and the copilot is the mock @phone", async ({ page }) => {
    const g = guard(page, s);
    await page.goto(`${s.url}/`);
    const ribbon = page.getByRole("complementary", { name: "Data provenance" });
    await expect(ribbon).toContainText("synthetic fixture", { timeout: 45_000 });
    await expect(page.getByRole("heading", { name: "Market and sector intelligence" })).toBeVisible();
    await noOverflowAndAxe(page, "demo home");
    await page.goto(`${s.url}/research`);
    await expect(page.getByTestId("synthetic-banner").first()).toContainText("SYNTHETIC_EXAMPLE");
    await expect(page.locator("#lab-status")).toContainText("1 experiment registered", { timeout: 60_000 });
    await noOverflowAndAxe(page, "demo research");
    await page.goto(`${s.url}/ask`);
    await expect(page.locator("h1, h2").first()).toBeVisible();
    await noOverflowAndAxe(page, "demo ask");
    g.expectClean();
  });

  test("searching a security in the demo interface: the compare page's listing search accepts a ticker @phone", async ({ page }) => {
    // The v2 interface has no global search palette (the layout mounts it only when v2 is OFF); the R-P20-10 palette repair is covered in the legacy interface below.
    const g = guard(page, s);
    await page.goto(`${s.url}/compare`);
    const add = page.getByRole("combobox", { name: "Add a listing" });
    await expect(add).toBeVisible({ timeout: 45_000 });
    await add.fill("AAA");
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("button", { name: "Remove AAA" })).toBeVisible();
    await expect(add).toHaveValue("");
    await add.fill("ZZZ");
    await page.keyboard.press("Enter");
    await expect(page.getByText(/not in this generation/)).toBeVisible();      // an unknown ticker is refused in words, not silently
    await noOverflowAndAxe(page, "demo compare");
    g.expectClean();
  });

  test("a watchlist survives a full stop and start, and the workspace is reopened, not re-seeded @restart", async () => {
    const marker = path.join(s.home, "workspaces", "lab", ".trendradar-workspace.json");
    const markerBefore = sha(readFileSync(marker));
    const profile = mkdtempSync(path.join(tmpdir(), "tr-browser-profile-"));
    const open = async (): Promise<BrowserContext> => chromium.launchPersistentContext(profile, { executablePath: browserExecutable, viewport: { width: 1280, height: 900 } });
    let ctx = await open();
    let page = ctx.pages()[0] ?? await ctx.newPage();
    await page.goto(`${s.url}/monitor`);
    await page.getByRole("textbox", { name: "New watchlist name" }).fill("Personal list");
    await page.getByRole("button", { name: "Create watchlist" }).click();
    await page.getByRole("combobox", { name: "Add a stock (ticker or listing ID)" }).fill("AAA");
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await expect(page.getByRole("region", { name: "Watchlists" })).toContainText("Personal list (1)");
    await ctx.close();
    expect(s.stop().code).toBe(0);
    expect(await portOpen(s.fe) || await portOpen(s.be), "nothing listens after stop").toBe(false);
    await s.start();                                                    // same ports, therefore the same browser origin
    ctx = await open();
    page = ctx.pages()[0] ?? await ctx.newPage();
    await page.goto(`${s.url}/monitor`);
    await expect(page.getByRole("combobox", { name: "Watchlist" })).toContainText("Personal list (1)");
    await page.goto(`${s.url}/research`);
    await expect(page.locator("#lab-status")).toContainText("1 experiment registered", { timeout: 60_000 });
    await ctx.close();
    expect(sha(readFileSync(marker)), "the seed marker is byte-identical: nothing was re-seeded").toBe(markerBefore);
  });

  test("page timings and memory are recorded (scripted lab measurement on a dev server, NOT field INP)", async ({ page }) => {
    const out: Record<string, { dcl: number; load: number; fcp: number | null }> = {};
    for (const route of ["/", "/research", "/monitor", "/ask"]) {
      await page.goto(`${s.url}${route}`, { waitUntil: "load" });
      out[route] = await page.evaluate(() => {
        const nav = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming;
        const fcp = performance.getEntriesByName("first-contentful-paint")[0];
        return { dcl: Math.round(nav.domContentLoadedEventEnd), load: Math.round(nav.loadEventEnd), fcp: fcp ? Math.round(fcp.startTime) : null };
      });
      expect(out[route].load, `${route} load`).toBeLessThan(15_000);          // generous: this only catches a pathological regression
    }
    perf.demoPageTimingsMs = out;
    perf.demoStackRssMB = Math.round(Number(spawnSync("sh", ["-c", "ps -axo rss,command | grep -E 'local-server|serve_workstation|next-server' | grep -v grep | awk '{s+=$1} END {print s/1024}'"], { encoding: "utf8" }).stdout));
  });

  test("stop leaves no process, listener or state behind", async () => {
    const r = s.stop();
    expect(r.code, r.out).toBe(0);
    expect(await portOpen(s.fe) || await portOpen(s.be)).toBe(false);
    expect(osListeners([s.be, s.fe])).toEqual([]);
    expect(procs(`local-server.mjs.*--port ${s.fe}`) + procs(`serve_workstation.py.*--port ${s.be}`), "no orphan server process").toBe(0);
    expect(existsSync(path.join(s.home, "run", "state.json")), "runtime state removed").toBe(false);
    expect(cli(s.home, ["status", "--json"]).code).toBe(3);
    await s.start();                                                    // leave one running instance for the afterAll stop to prove idempotence
    expect(s.stop().code).toBe(0);
    expect(s.stop().code).toBe(0);
  });
});

test.describe.serial("legacy interface (the original dashboard on the local snapshot)", () => {
  const s = new Stack("legacy");
  let firstTicker = "";
  test.beforeAll(async () => { const t0 = Date.now(); await s.start(); perf.legacyColdStartSeconds = (Date.now() - t0) / 1000; });
  test.afterAll(() => { s.stop(); });

  test("healthy, loopback-only, and v2 features are off @phone", async () => {
    expect(s.status()).toMatchObject({ running: true, healthy: true, all_loopback: true, ui: "legacy" });
    for (const route of ["/research", "/monitor", "/ask", "/ops", "/candidates", "/replay", "/relationships", "/sources"]) expect(await rawGet(s.fe, route), route).toBe(404);
    expect(await rawGet(s.fe, "/", "evil.example.com")).toBe(403);
  });

  test("the leaderboard shows the snapshot, filters and sorts, and every other legacy page renders @phone", async ({ page }) => {
    const board = await (await page.request.get(`${s.url}/data/leaderboard.json`)).json();
    expect(Array.isArray(board) && board.length > 0, "a snapshot is present").toBe(true);
    firstTicker = board[0].ticker;
    const g = guard(page, s, LEGACY_ALLOWED);   // the legacy API is default-denied by design
    await page.goto(`${s.url}/`);
    await expect(page.getByRole("heading", { name: "Momentum Leaderboard" })).toBeVisible({ timeout: 45_000 });
    const rows = page.locator("table tbody tr");
    await expect(rows.first()).toContainText(firstTicker);
    const all = await rows.count();
    await page.getByRole("button", { name: "Breakouts" }).click();
    await expect.poll(() => rows.count()).toBeLessThan(all);
    await page.getByRole("button", { name: "All stocks" }).click();
    await page.getByRole("button", { name: /^Price$/ }).first().click();
    await expect(rows.first()).not.toContainText(firstTicker);
    await noOverflowAndAxe(page, "legacy leaderboard");
    for (const route of ["/compare", "/sectors", "/watchlist", "/docs", `/stock/${encodeURIComponent(firstTicker)}`]) {
      const response = await page.goto(`${s.url}${route}`, { waitUntil: "load" });
      expect(response?.status(), route).toBeLessThan(400);
      await expect(page.locator("h1, h2").first(), route).toBeVisible({ timeout: 30_000 });
      if (route.startsWith("/stock/")) await expect(page.locator("canvas").first(), "the price chart is drawn from the snapshot even though the chart API is denied").toBeVisible({ timeout: 30_000 });
    }
    g.expectClean();
    expect([...g.seen].length, "the denied legacy API really was asked (otherwise the allowance is stale)").toBeGreaterThan(0);
  });

  test("the legacy search palette keeps typed text and focus when its data finishes loading AFTER typing (R-P20-10 regression) @phone", async ({ page }) => {
    let armed = false, fired = false;
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/data/leaderboard.json", async route => {
      if (armed) { fired = true; await gate; }                       // hold ONLY the palette's own load; everything before it passes straight through
      await route.continue();
    });
    await page.goto(`${s.url}/`);
    await expect(page.getByRole("heading", { name: "Momentum Leaderboard" })).toBeVisible({ timeout: 45_000 });
    armed = true;
    const dialog = page.getByRole("dialog");
    await expect(async () => { await page.getByRole("button", { name: "Search stocks" }).click(); await expect(dialog).toBeVisible({ timeout: 2000 }); }).toPass({ timeout: 20_000 });
    const input = dialog.locator("input").first();
    const typed = firstTicker.slice(0, 3);
    await input.fill(typed);
    await expect.poll(() => fired, { message: "the palette's data request must be in flight while the text is typed" }).toBe(true);
    await expect(dialog).not.toContainText(firstTicker);              // nothing to match yet: the load is genuinely still pending
    release();                                                       // now the data finishes with the user mid-typing
    await expect(dialog).toContainText(firstTicker, { timeout: 15_000 });   // the synchronisation point: results appeared
    await expect(input).toHaveValue(typed);
    await expect(input).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(page.getByRole("button", { name: "Search stocks" })).toBeFocused();
  });

  test("a legacy watchlist star persists across a full restart", async () => {
    const profile = mkdtempSync(path.join(tmpdir(), "tr-legacy-profile-"));
    const open = async (): Promise<BrowserContext> => chromium.launchPersistentContext(profile, { executablePath: browserExecutable, viewport: { width: 1280, height: 900 } });
    let ctx = await open();
    let page = ctx.pages()[0] ?? await ctx.newPage();
    await page.goto(`${s.url}/`);                                       // the star is on each leaderboard row
    const star = page.getByRole("button", { name: `Add ${firstTicker} to watchlist` });
    await expect(star).toBeVisible({ timeout: 45_000 });
    await star.click();
    await expect(page.getByRole("button", { name: `Remove ${firstTicker} from watchlist` })).toBeVisible();
    const stored = await page.evaluate(() => JSON.stringify(Object.entries(localStorage).filter(([k]) => /watch/i.test(k))));
    expect(stored).toContain(firstTicker);
    await ctx.close();
    expect(s.stop().code).toBe(0);
    await s.start();
    ctx = await open();
    page = ctx.pages()[0] ?? await ctx.newPage();
    await page.goto(`${s.url}/watchlist`);
    await expect(page.getByText(firstTicker).first()).toBeVisible({ timeout: 30_000 });
    await ctx.close();
  });

  test("legacy data modes: off shows why it is empty, private serves the private copy, public the repository copy, auto prefers private @phone", async ({ page }) => {
    expect(s.stop().code).toBe(0);
    expect(cli(s.home, ["data", "adopt-private"]).code).toBe(0);
    expect(cli(s.home, ["data", "verify-private"]).code).toBe(0);
    const repoStatus = readFileSync(path.resolve(__dirname, "../../public/data/status.json"));
    const privateFile = path.join(s.home, "private-data", "legacy-snapshot", "status.json");
    writeFileSync(privateFile, JSON.stringify({ ...JSON.parse(readFileSync(privateFile, "utf8")), private_copy_marker: "tr-personal-test" }));   // make the two copies distinguishable (disposable home)
    const privateStatus = readFileSync(privateFile);
    expect(sha(privateStatus)).not.toBe(sha(repoStatus));
    const cases: Array<[string, string, number]> = [["off", "off", 404], ["private", "private", 200], ["public", "public", 200], ["auto", "private", 200]];
    for (const [flag, effective, code] of cases) {
      const r = cli(s.home, ["start", "--detach", "--ui", "legacy", "--frontend", "dev", "--legacy-data", flag, "--backend-port", String(s.be), "--frontend-port", String(s.fe)]);
      expect(r.code, r.out).toBe(0);
      expect(s.status().legacy_data, `${flag}: the effective mode`).toBe(effective);
      const served = await rawFetch(s.fe, "/data/status.json");
      expect(served.status, `${flag} ${lastRawError}`).toBe(code);
      if (code === 200) expect(sha(served.body), `${flag}: which copy is served`).toBe(sha(effective === "private" ? privateStatus : repoStatus));
      expect((await rawFetch(s.fe, "/data/leaked.json")).status, `${flag}: unknown file`).toBe(404);
      for (const variant of ENCODED_DATA_VARIANTS) {                         // the containment must not depend on how the path is spelled
        const v = await rawFetch(s.fe, variant);
        expect(v.status, `${flag}: ${variant}`).toBe(code);
        if (code === 200) expect(sha(v.body), `${flag}: ${variant} serves the SAME copy`).toBe(sha(effective === "private" ? privateStatus : repoStatus));
      }
      await page.goto(`${s.url}/`);
      if (effective === "off") {
        await expect(page.getByRole("alert").filter({ hasText: "Leaderboard data is unavailable" })).toContainText("switched off", { timeout: 45_000 });
        await expect(page.locator("table tbody tr")).toHaveCount(0);
      } else {
        await expect(page.locator("table tbody tr").first()).toBeVisible({ timeout: 45_000 });
      }
      expect(s.stop().code).toBe(0);
    }
  });
});
