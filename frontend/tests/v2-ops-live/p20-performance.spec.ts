import { expect, test } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

type Shift = { at_ms: number; value: number; sources: string[] };
type Sample = { mode: string; iteration: number; population: number | null; response_bytes: number | null; ttfb_ms: number | null; fcp_ms: number | null; lcp_ms: number | null; cls: number | null; shift_events: Shift[]; inp_ms: number | null; interaction_ready_ms: number | null; storage_keys: number; storage_utf8_bytes: number; ui_state: string };
test.setTimeout(180_000);
test("core workstation cold, warm and full API outage timings on backend-produced population", async ({ page, context }) => {
  const samples: Sample[] = [];
  const raw = (await context.browser()!.version());
  const cdp = await context.newCDPSession(page);
  const observe = () => {
    (window as unknown as { __trPerf: { lcp: number | null; cls: number; shifts: Shift[]; inp: number | null } }).__trPerf = { lcp: null, cls: 0, shifts: [], inp: null };
    const p = (window as unknown as { __trPerf: { lcp: number | null; cls: number; shifts: Shift[]; inp: number | null } }).__trPerf;
    try { new PerformanceObserver(l => { for (const e of l.getEntries()) p.lcp = e.startTime; }).observe({ type: "largest-contentful-paint", buffered: true }); } catch { /* unsupported */ }
    try { new PerformanceObserver(l => { for (const e of l.getEntries() as (PerformanceEntry & { value?: number; hadRecentInput?: boolean; sources?: { node?: Node }[] })[]) if (!e.hadRecentInput) {
      p.cls += e.value || 0;
      if (p.shifts.length < 30) p.shifts.push({ at_ms: e.startTime, value: e.value || 0, sources: (e.sources || []).slice(0, 5).map(s => { const n = s.node; return n instanceof Element ? `${n.tagName.toLowerCase()}${n.id ? `#${n.id}` : ""}.${String(n.className).slice(0, 50)}` : "unknown"; }) });
    } }).observe({ type: "layout-shift", buffered: true }); } catch { /* unsupported */ }
    try { new PerformanceObserver(l => { for (const e of l.getEntries() as (PerformanceEntry & { duration: number })[]) p.inp = Math.max(p.inp || 0, e.duration); }).observe({ type: "event", buffered: true, durationThreshold: 16 } as PerformanceObserverInit); } catch { /* unsupported */ }
  };
  await page.addInitScript(observe);
  for (const mode of ["cold", "warm", "outage_cached", "outage_snapshot"] as const) for (let iteration = 1; iteration <= 3; iteration++) {
    if (mode === "cold") { await cdp.send("Network.clearBrowserCache"); await context.clearCookies(); await page.evaluate(() => localStorage.clear()).catch(() => undefined); }
    if (mode === "outage_snapshot") await page.evaluate(() => localStorage.clear());
    if (mode.startsWith("outage")) await page.route("**/api/**", route => route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":{"code":"STORE_UNAVAILABLE"}}' }));
    let responseBytes: number | null = null, population: number | null = null;
    page.on("response", async r => { if (!r.url().includes("/api/v2/serving/leaderboard") || !r.ok()) return; try { const body = await r.body(); responseBytes = body.byteLength; const data = JSON.parse(body.toString()); population = data?.quality?.expected_count ?? null; } catch { /* unavailable is explicitly null */ } });
    const start = Date.now(); await page.goto("/", { waitUntil: "domcontentloaded" });
    const screenshots = process.env.TR_P20_PERF_SCREENSHOTS;
    if (screenshots && mode === "cold" && iteration === 1) { mkdirSync(screenshots, { recursive: true }); await page.screenshot({ path: join(screenshots, "core-before-data.png") }); }
    await expect(page.getByRole("status").first()).toContainText(/Live API|Offline|Data unavailable|Data rights blocked|Partial generation/, { timeout: 30_000 });
    if (screenshots && mode === "cold" && iteration === 1) await page.screenshot({ path: join(screenshots, "core-after-data.png"), fullPage: true });
    const ready = Date.now() - start;
    if (!mode.startsWith("outage")) { await expect.poll(() => population).toBe(601); }
    await page.waitForTimeout(1500);  // allow LCP and layout-shift observer to settle; not a performance budget
    const nextPage = page.getByRole("button", { name: "Next page" });
    if (await nextPage.isEnabled()) { await nextPage.click(); await expect(page.getByText("Page 2 of 7")).toBeVisible(); await page.waitForTimeout(200); }
    const measurements = await page.evaluate(() => {
      const p = (window as unknown as { __trPerf: { lcp: number | null; cls: number; shifts: Shift[]; inp: number | null } }).__trPerf;
      const n = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
      const f = performance.getEntriesByName("first-contentful-paint")[0];
      const storageBytes = [localStorage,sessionStorage].reduce((total,storage) => total + Object.keys(storage).reduce((sum,key) => sum + new TextEncoder().encode(key + (storage.getItem(key) || "")).byteLength,0),0);
      return { ttfb: n ? n.responseStart - n.requestStart : null, fcp: f?.startTime ?? null, lcp: p.lcp, cls: p.cls, shifts: p.shifts, inp: p.inp, storage: localStorage.length + sessionStorage.length, storageBytes, state: document.querySelector('[role="status"]')?.textContent || "" };
    });
    samples.push({ mode, iteration, population, response_bytes: responseBytes, ttfb_ms: measurements.ttfb, fcp_ms: measurements.fcp, lcp_ms: measurements.lcp, cls: measurements.cls, shift_events: measurements.shifts, inp_ms: measurements.inp, interaction_ready_ms: ready, storage_keys: measurements.storage, storage_utf8_bytes: measurements.storageBytes, ui_state: measurements.state.trim().slice(0, 200) });
    if (mode.startsWith("outage")) await page.unroute("**/api/**");
  }
  const output = process.env.TR_P20_PERF_OUTPUT;
  if (output) { mkdirSync(dirname(output), { recursive: true }); writeFileSync(output, JSON.stringify({ schema: "P20_CORE_BROWSER_PERF_V1", fixture: "actual_backend_601_synthetic", browser: raw, viewport: page.viewportSize(), samples }, null, 2) + "\n"); }
  expect(samples.filter(s => s.mode === "cold" || s.mode === "warm").every(s => s.population === 601 && (s.response_bytes || 0) > 0)).toBe(true);
  expect(samples.filter(s => s.mode.startsWith("outage")).every(s => /Offline|unavailable|blocked/i.test(s.ui_state))).toBe(true);
});
