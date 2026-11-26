import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

const ORIGIN = "http://127.0.0.1:3102";

test("the disabled frontend refuses assistant API requests locally before the generic backend proxy", async ({ request }) => {
  for (const method of ["GET", "POST", "DELETE"]) {
    const response = await request.fetch(`${ORIGIN}/api/v2/assistant/plan`, { method, data: "malformed private fixture input", headers: { "Content-Type": "application/json" } });
    expect(response.status()).toBe(403);
    expect(await response.json()).toEqual({ detail: { schema_version: "P19_V1", code: "ASSISTANT_DISABLED" } });
    expect(response.headers()["cache-control"]).toContain("no-store");
  }
  const manifest = JSON.parse(await readFile(join(process.cwd(), ".next", "routes-manifest.json"), "utf8"));
  expect(manifest.rewrites.beforeFiles).toContainEqual(expect.objectContaining({ source: "/api/v2/assistant/:path*", destination: "/assistant-disabled-api/:path*" }));
});

// Every spelling a client could try for the disabled route.
const PATHS = ["/sources", "/sources/", "/Sources", "/SOURCES/", "//sources", "/%73ources", "/sources?x=1", "/sources#frag", "/sources.rsc", "/sources.html", "/sources/index.html",
  "/sources.segments/_tree.segment.rsc", "/sources/..;/sources", "/sources%2f", "/_next/data/build/sources.json"];

test("the disabled context route answers 404 for every spelling and serves nothing of the page", async ({ request }) => {
  for (const path of PATHS) {
    const response = await request.get(`${ORIGIN}${path}`, { maxRedirects: 0, failOnStatusCode: false });   // absolute, so "//sources" is a path and not a host
    expect([404, 308, 307, 400], path).toContain(response.status());
    if (response.status() >= 300 && response.status() < 400) {
      // A redirect (for example trailing-slash normalisation) must itself lead to a 404, never to a page.
      const target = response.headers()["location"];
      const followed = await request.get(new URL(target ?? "/", ORIGIN).toString(), { failOnStatusCode: false });
      expect(followed.status(), `${path} -> ${target}`).toBe(404);
    }
    const body = await response.text();
    for (const marker of ["Data sources and rights", "Real candidate sources", "Synthetic fixture sources"]) expect(body, path).not.toContain(marker);
  }
});

test("the build's own route table carries the disabled-route rewrite", async () => {
  const manifest = JSON.parse(await readFile(join(process.cwd(), ".next", "routes-manifest.json"), "utf8"));
  const before = manifest.rewrites?.beforeFiles ?? [];
  expect(before.some((rule: { source: string; destination: string }) => rule.source === "/sources" && rule.destination === "/__context_sources_disabled__")).toBe(true);
});

const RELATIONSHIP_PATHS = ["/relationships", "/relationships/", "/Relationships", "//relationships", "/%72elationships", "/relationships?entity_id=macro%3Acrude", "/relationships.rsc", "/relationships.html"];

test("the disabled relationship explorer answers 404 for every spelling and serves nothing of the page", async ({ request }) => {
  for (const path of RELATIONSHIP_PATHS) {
    const response = await request.get(`${ORIGIN}${path}`, { maxRedirects: 0, failOnStatusCode: false });
    expect([404, 308, 307, 400], path).toContain(response.status());
    if (response.status() >= 300 && response.status() < 400) {
      const followed = await request.get(new URL(response.headers()["location"] ?? "/", ORIGIN).toString(), { failOnStatusCode: false });
      expect(followed.status(), path).toBe(404);
    }
    const body = await response.text();
    for (const marker of ["Macro and sector relationships", "Relationship evidence"]) expect(body, path).not.toContain(marker);
  }
  const manifest = JSON.parse(await readFile(join(process.cwd(), ".next", "routes-manifest.json"), "utf8"));
  expect((manifest.rewrites?.beforeFiles ?? []).some((rule: { source: string; destination: string }) => rule.source === "/relationships" && rule.destination === "/__relationships_disabled__")).toBe(true);
});

const MONITOR_PATHS = ["/monitor", "/monitor/", "/Monitor", "//monitor", "/%6Donitor", "/monitor?x=1", "/monitor.rsc", "/monitor.html"];
const REPLAY_PATHS = ["/replay", "/replay/", "/Replay", "//replay", "/%72eplay", "/replay?x=1", "/replay.rsc", "/replay.html"];

test("the disabled monitor answers 404 for every spelling and serves nothing of the page", async ({ request }) => {
  for (const path of MONITOR_PATHS) {
    const response = await request.get(`${ORIGIN}${path}`, { maxRedirects: 0, failOnStatusCode: false });
    expect([404, 308, 307, 400], path).toContain(response.status());
    if (response.status() >= 300 && response.status() < 400) {
      const followed = await request.get(new URL(response.headers()["location"] ?? "/", ORIGIN).toString(), { failOnStatusCode: false });
      expect(followed.status(), path).toBe(404);
    }
    const body = await response.text();
    for (const marker of ["Watch stocks, write down why", "Research theses", "What changed since your last visit"]) expect(body, path).not.toContain(marker);
  }
  const manifest = JSON.parse(await readFile(join(process.cwd(), ".next", "routes-manifest.json"), "utf8"));
  expect((manifest.rewrites?.beforeFiles ?? []).some((rule: { source: string; destination: string }) => rule.source === "/monitor" && rule.destination === "/__monitor_disabled__")).toBe(true);
});

test("with the monitor flag off, nothing writes monitor state and only the watchlist facade reads its own key", async ({ page }) => {
  await page.addInitScript(() => {
    const touched: string[] = [];
    (window as unknown as { __touched: string[] }).__touched = touched;
    const get = Storage.prototype.getItem, set = Storage.prototype.setItem;
    Storage.prototype.getItem = function (k: string) { if (String(k).startsWith("trendradar.monitor")) touched.push(`get:${k}`); return get.call(this, k); };
    Storage.prototype.setItem = function (k: string, v: string) { if (String(k).startsWith("trendradar.monitor")) touched.push(`set:${k}`); return set.call(this, k, v); };
  });
  for (const path of ["/watchlist", "/"]) {
    await page.goto(path, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(500);
  }
  // The star-button facade owns the watchlist key in every build and may READ it; the monitor bridge (hooks) must not run, and nothing may be WRITTEN or created.
  const touched = await page.evaluate(() => (window as unknown as { __touched: string[] }).__touched);
  expect(touched.filter(t => t.startsWith("set:"))).toEqual([]);
  expect(touched.every(t => t === "get:trendradar.monitor.v2")).toBe(true);
});

test("the disabled replay answers 404 for every spelling and serves nothing of the page", async ({ request }) => {
  for (const path of REPLAY_PATHS) {
    const response = await request.get(`${ORIGIN}${path}`, { maxRedirects: 0, failOnStatusCode: false });
    expect([404, 308, 307, 400], path).toContain(response.status());
    if (response.status() >= 300 && response.status() < 400) {
      const followed = await request.get(new URL(response.headers()["location"] ?? "/", ORIGIN).toString(), { failOnStatusCode: false });
      expect(followed.status(), path).toBe(404);
    }
    const body = await response.text();
    for (const marker of ["Reconstruct what could have been known", "Choose a moment", "Realized after the decision"]) expect(body, path).not.toContain(marker);
  }
  const manifest = JSON.parse(await readFile(join(process.cwd(), ".next", "routes-manifest.json"), "utf8"));
  expect((manifest.rewrites?.beforeFiles ?? []).some((rule: { source: string; destination: string }) => rule.source === "/replay" && rule.destination === "/__replay_disabled__")).toBe(true);
});

const RESEARCH_PATHS = ["/research", "/research/", "/Research", "//research", "/%72esearch", "/research?x=1", "/research.rsc", "/research.html"];

test("the disabled research laboratory answers 404 for every spelling, serves nothing of the page and its rewrite is in the route table", async ({ request }) => {
  for (const path of RESEARCH_PATHS) {
    const response = await request.get(`${ORIGIN}${path}`, { maxRedirects: 0, failOnStatusCode: false });
    expect([404, 308, 307, 400], path).toContain(response.status());
    if (response.status() >= 300 && response.status() < 400) {
      const followed = await request.get(new URL(response.headers()["location"] ?? "/", ORIGIN).toString(), { failOnStatusCode: false });
      expect(followed.status(), path).toBe(404);
    }
    const body = await response.text();
    for (const marker of ["Preregister a hypothesis", "Hypothesis builder", "Run held-out test", "SYNTHETIC_EXAMPLE"]) expect(body, path).not.toContain(marker);
  }
  const manifest = JSON.parse(await readFile(join(process.cwd(), ".next", "routes-manifest.json"), "utf8"));
  expect((manifest.rewrites?.beforeFiles ?? []).some((rule: { source: string; destination: string }) => rule.source === "/research" && rule.destination === "/__research_disabled__")).toBe(true);
});

test("with the laboratory flags off the nav keeps its placeholder and no research request is ever made", async ({ page }) => {
  const seen: string[] = [];
  page.on("request", request => { if (request.url().includes("/api/v2/research")) seen.push(`${request.method()} ${request.url()}`); });
  for (const path of ["/", "/research", "/replay"]) {
    await page.goto(path, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(400);
  }
  await page.goto("/", { waitUntil: "domcontentloaded" });
  const nav = page.getByRole("navigation", { name: "Primary" });
  await expect(nav).toContainText("Research · unavailable");
  await expect(nav.getByRole("link", { name: "Research lab" })).toHaveCount(0);
  const response = await page.goto("/research", { waitUntil: "domcontentloaded" });
  expect(response?.status()).toBe(404);
  await expect(page.getByText("Hypothesis builder")).toHaveCount(0);
  expect(seen).toEqual([]);
});

const EVENT_STUDY_PATHS = ["/event-studies", "/event-studies/", "/Event-studies", "//event-studies", "/%65vent-studies", "/event-studies?x=1", "/event-studies.rsc", "/event-studies.html"];
test("disabled event studies return 404 without research content for every path spelling", async ({ request }) => {
  for (const path of EVENT_STUDY_PATHS) {
    const response = await request.get(`${ORIGIN}${path}`, { maxRedirects:0, failOnStatusCode:false });
    expect([404,308,307,400],path).toContain(response.status());
    if (response.status()>=300 && response.status()<400) {
      const followed = await request.get(new URL(response.headers()["location"]??"/",ORIGIN).toString(),{failOnStatusCode:false});
      expect(followed.status(),path).toBe(404);
    }
    const body = await response.text();
    for (const marker of ["Preregister a cohort and hypothesis","Study verified events as known at the time","Event cohort, evidence and exclusions"]) expect(body,path).not.toContain(marker);
  }
  const manifest = JSON.parse(await readFile(join(process.cwd(),".next","routes-manifest.json"),"utf8"));
  expect((manifest.rewrites?.beforeFiles??[]).some((r:{source:string;destination:string})=>r.source==="/event-studies" && r.destination==="/__event_studies_disabled__")).toBe(true);
});
test("disabled event studies have no navigation link or API side effects", async ({ page }) => {
  const seen:string[]=[];
  page.on("request",r=>{if(r.url().includes("/api/v2/event-studies"))seen.push(r.url());});
  await page.goto("/");
  await expect(page.getByRole("navigation",{name:"Primary"}).getByRole("link",{name:"Event studies"})).toHaveCount(0);
  const response=await page.goto("/event-studies");expect(response?.status()).toBe(404);
  expect(seen).toEqual([]);
});

const CANDIDATE_PATHS = ["/candidates", "/candidates/", "/Candidates", "//candidates", "/%63andidates", "/candidates?x=1", "/candidates.rsc", "/candidates.html"];
test("disabled candidate models return 404 without page content for every path spelling", async ({ request }) => {
  for (const path of CANDIDATE_PATHS) {
    const response = await request.get(`${ORIGIN}${path}`, { maxRedirects: 0, failOnStatusCode: false });
    expect([404, 308, 307, 400], path).toContain(response.status());
    if (response.status() >= 300 && response.status() < 400) {
      const followed = await request.get(new URL(response.headers()["location"] ?? "/", ORIGIN).toString(), { failOnStatusCode: false });
      expect(followed.status(), path).toBe(404);
    }
    const body = await response.text();
    for (const marker of ["EXPERIMENTAL — not a ranking", "Candidate models", "Preregister a new candidate study", "Shadow monitoring"]) expect(body, path).not.toContain(marker);
  }
  const manifest = JSON.parse(await readFile(join(process.cwd(), ".next", "routes-manifest.json"), "utf8"));
  expect((manifest.rewrites?.beforeFiles ?? []).some((r: { source: string; destination: string }) => r.source === "/candidates" && r.destination === "/__candidates_disabled__")).toBe(true);
});
test("disabled candidate models have no navigation link and issue no candidate API request", async ({ page }) => {
  const seen: string[] = [];
  page.on("request", r => { if (r.url().includes("/api/v2/candidates")) seen.push(r.url()); });
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Candidate models" })).toHaveCount(0);
  const response = await page.goto("/candidates"); expect(response?.status()).toBe(404);
  await expect(page.getByText("EXPERIMENTAL — not a ranking")).toHaveCount(0);
  await page.waitForTimeout(400);
  expect(seen).toEqual([]);
});

const ASSISTANT_PATHS = ["/ask", "/ask/", "/Ask", "//ask", "/%61sk", "/ask?question=x", "/ask.rsc", "/ask.html"];
test("disabled assistant is a real404 with no active research UI", async ({ request }) => {
  for (const path of ASSISTANT_PATHS) {
    const response = await request.get(`${ORIGIN}${path}`, { maxRedirects: 0, failOnStatusCode: false });
    expect([404, 308, 307, 400], path).toContain(response.status());
    if (response.status() >= 300 && response.status() < 400) {
      const followed = await request.get(new URL(response.headers()["location"] ?? "/", ORIGIN).toString(), { failOnStatusCode: false });
      expect(followed.status(), path).toBe(404);
    }
    const body = await response.text();
    for (const marker of ["Inspect research plan", "Local deterministic mock", "Analyst context"]) expect(body, path).not.toContain(marker);
  }
  const manifest = JSON.parse(await readFile(join(process.cwd(), ".next", "routes-manifest.json"), "utf8"));
  expect((manifest.rewrites?.beforeFiles ?? []).some((r: { source: string; destination: string }) => r.source === "/ask" && r.destination === "/__assistant_disabled__")).toBe(true);
});
test("disabled assistant has no navigation link or assistantAPI requests", async ({ page }) => {
  const calls: string[] = [];
  page.on("request", r => { if (r.url().includes("/api/v2/assistant")) calls.push(r.url()); });
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Ask TrendRadar" })).toHaveCount(0);
  expect((await page.goto("/ask"))?.status()).toBe(404);
  expect(calls).toEqual([]);
});
