import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";
import { createHash } from "node:crypto";
import { mkdtempSync } from "node:fs";
import http from "node:http";
import net from "node:net";
import { spawnSync } from "node:child_process";
import { tmpdir } from "node:os";
import path from "node:path";

// The personal workstation, driven through its REAL launcher in a disposable state directory (never the owner's). Nothing here talks to a provider, a scan or the
// network: the guard fails any request that leaves loopback.
export const launcher = path.resolve(__dirname, "../../../trendradar");
export const ENCODED_DATA_VARIANTS = ["/%64ata/status.json", "/data%2Fstatus.json", "/data%2fstatus.json", "/DATA/status.json", "//data/status.json", "/./data/status.json", "/data%252Fstatus.json", "/%44%41%54%41/status.json"];
export const AXE_ROUTES = new Set(["/watchlist", "/sources", "/monitor", "/replay", "/relationships", "/ops", "/candidates"]);
export const ROUTES_DEMO = ["/", "/compare", "/sectors", "/watchlist", "/docs", "/sources", "/monitor", "/research", "/replay", "/ask", "/ops", "/relationships", "/candidates"];

// DEMO_ALLOWED / LEGACY_ALLOWED are filled in from observation (see the stated reasons); anything else that is >= 400 fails the test.
export const DEMO_ALLOWED: Allowed[] = [
  { status: 403, path: /^\/api\/v2\/candidates\/capabilities$/, on: /^\/candidates$/, why: "the candidate lab is only seeded in the `candidates` profile; the lab profile says so", required: true },
  { status: 503, path: /^\/api\/leaderboard$/, on: /^\/watchlist$/, why: "the ORIGINAL browser-star watchlist page sometimes asks the legacy API, which this interface does not run (timing-dependent, so not required to fire)" },
  { status: 404, path: /^\/data\/leaderboard\.json$/, on: /^\/watchlist$/, why: "...and sometimes then the legacy snapshot, which the demo interface never serves (a conditional fallback, so not required to fire)" },
];
export const LEGACY_ALLOWED: Allowed[] = ["scan\\/status", "leaderboard", "sectors", "stock\\/[^/]+", "stock\\/[^/]+\\/chart"].map(name => (
  { status: 403, path: new RegExp(`^\\/api\\/${name}$`), why: "the legacy v1 API is default-denied (PRODUCTION_AUTH_UNAVAILABLE); the dashboard falls back to the snapshot by design" }));

export function cli(home: string, args: string[], timeout = 420_000) {
  const r = spawnSync(launcher, args, { env: { PATH: process.env.PATH ?? "", HOME: process.env.HOME ?? "", TMPDIR: process.env.TMPDIR ?? "/tmp", LANG: "en_US.UTF-8", TRENDRADAR_HOME: home } as unknown as NodeJS.ProcessEnv, encoding: "utf8", timeout });
  return { code: r.status, out: `${r.stdout ?? ""}${r.stderr ?? ""}` };
}

export async function freePort(): Promise<number> {
  return new Promise(resolve => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = (s.address() as net.AddressInfo).port; s.close(() => resolve(p)); }); });
}

export let lastRawError = "";
export function rawFetch(port: number, urlPath: string, host?: string, extra: Record<string, string> = {}): Promise<{ status: number; body: Buffer }> {
  return new Promise(resolve => {
    const req = http.request({ host: "127.0.0.1", port, path: urlPath, method: "GET", headers: { ...(host ? { Host: host } : {}), ...extra }, timeout: 15_000, agent: false }, res => {
      const chunks: Buffer[] = [];
      res.on("data", c => chunks.push(c)); res.on("end", () => resolve({ status: res.statusCode ?? 0, body: Buffer.concat(chunks) }));
    });
    req.on("error", e => { lastRawError = String(e); resolve({ status: 0, body: Buffer.alloc(0) }); }); req.on("timeout", () => { req.destroy(); resolve({ status: 0, body: Buffer.alloc(0) }); }); req.end();
  });
}
export async function rawGet(port: number, urlPath: string, host?: string, extra: Record<string, string> = {}): Promise<number> { return (await rawFetch(port, urlPath, host, extra)).status; }
export const sha = (b: Buffer | string) => createHash("sha256").update(b).digest("hex");
/** Independent of the launcher's own audit: ask the OS which sockets are listening on these two ports. */
export function osListeners(ports: number[]): string[] {
  const r = spawnSync("lsof", ["-nP", "-iTCP", "-sTCP:LISTEN"], { encoding: "utf8" });
  return r.stdout.split("\n").filter(l => ports.some(p => new RegExp(`:${p} \\(LISTEN\\)`).test(l))).map(l => l.trim().split(/\s+/).slice(-2, -1)[0]);
}
export function procs(pattern: string): number { return spawnSync("pgrep", ["-f", pattern], { encoding: "utf8" }).stdout.split("\n").filter(Boolean).length; }

export function portOpen(port: number, host = "127.0.0.1"): Promise<boolean> {
  return new Promise(resolve => { const s = net.connect(port, host); s.on("connect", () => { s.destroy(); resolve(true); }); s.on("error", () => resolve(false)); });
}

export type Allowed = { status: number; path: RegExp; on?: RegExp; why: string; required?: boolean };
/** Fails on: any >=400 same-origin response, any request/websocket outside the stack's own two loopback origins, any page error or console error. Each allowance is an exact
 *  (status, path[, page]) with a stated reason; `seen` records which ones really fired so a stale allowance can be noticed. */
export function guard(page: Page, stack: { fe: number; be: number }, allow: Allowed[] = []) {
  const bad: string[] = [], external: string[] = [], errors: string[] = [], seen = new Set<string>(), posts: string[] = [];
  const origins = new Set([`127.0.0.1:${stack.fe}`, `localhost:${stack.fe}`, `127.0.0.1:${stack.be}`, `localhost:${stack.be}`]);
  const permitted = (status: number, pathname: string, on: string) => allow.find(a => a.status === status && a.path.test(pathname) && (!a.on || a.on.test(on)));
  const allowedUrls = new Set<string>();
  page.on("response", r => {
    const u = new URL(r.url());
    if (r.status() < 400 || !origins.has(u.host)) return;
    const on = new URL(page.url()).pathname, hit = permitted(r.status(), u.pathname, on);
    if (hit) { seen.add(`${hit.status} ${hit.path.source}`); allowedUrls.add(u.pathname); } else bad.push(`${r.status()} ${u.pathname} (while on ${on})`);
  });
  page.on("request", r => { if (r.method() !== "GET" && r.method() !== "HEAD" && r.method() !== "OPTIONS") posts.push(`${r.method()} ${new URL(r.url()).pathname}`); });
  page.on("request", r => { const u = new URL(r.url()); if (!origins.has(u.host)) external.push(r.url()); });
  page.on("websocket", w => { if (!origins.has(new URL(w.url()).host)) external.push(w.url()); });
  page.on("pageerror", e => errors.push(String(e).slice(0, 200)));
  page.on("console", m => {
    if (m.type() !== "error") return;
    const loc = m.location().url ? new URL(m.location().url) : null;
    if (/Failed to load resource/.test(m.text()) && loc && allowedUrls.has(loc.pathname)) return;      // only for the URLs already allowed above
    errors.push(m.text().slice(0, 200));
  });
  return { bad, external, errors, seen, posts, expectClean() { expect({ bad, external, errors }).toEqual({ bad: [], external: [], errors: [] }); } };
}

export async function noOverflowAndAxe(page: Page, label: string) {
  const [scroll, inner] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
  let who = "";
  if (scroll > inner) who = " — " + (await page.evaluate(() => {
    const out: string[] = [];
    for (const e of Array.from(document.querySelectorAll("body *"))) {
      const r = e.getBoundingClientRect();
      if (r.right <= innerWidth + 1 || r.width === 0) continue;
      let fits = false;
      for (let a = e.parentElement; a && a !== document.body; a = a.parentElement) { if (getComputedStyle(a).overflowX !== "visible" && a.getBoundingClientRect().right <= innerWidth + 1) { fits = true; break; } }
      if (fits) continue;                                                                    // clipped by some ancestor that fits the viewport (e.g. a scroll region): not a page overflow
      out.push(`${e.tagName}.${String(e.className).slice(0, 60)} right=${Math.round(r.right)}`);
    }
    if (out.length) return out.slice(0, 5).join(" | ");
    const culprits: string[] = [];                                                          // bisect: hide each element in turn and see whether the document stops being too wide
    const walk = (root: Element, depth: number) => {
      for (const child of Array.from(root.children)) {
        const el = child as HTMLElement, before = el.style.display;
        el.style.display = "none";
        const fixed = document.documentElement.scrollWidth <= innerWidth;
        el.style.display = before;
        if (fixed) { if (depth >= 6 || el.children.length === 0) culprits.push(`${el.tagName}.${String(el.className).slice(0, 80)}`); else walk(el, depth + 1); }
      }
    };
    walk(document.body, 0);
    if (culprits.length) return `culprit: ${culprits.slice(0, 3).join(" | ")}`;
    const wide: string[] = [];
    for (const e of Array.from(document.querySelectorAll("*"))) {
      const r = e.getBoundingClientRect();
      if (Math.round(r.right) >= document.documentElement.scrollWidth - 1 && r.width > 0) {
        const chain: string[] = [];
        for (let a: Element | null = e; a && chain.length < 5; a = a.parentElement) chain.push(`${a.tagName}[${getComputedStyle(a).overflowX}/${getComputedStyle(a).position}] r=${Math.round(a.getBoundingClientRect().right)}`);
        wide.push(chain.join(" < "));
      }
    }
    return `documentElement.scrollWidth=${document.documentElement.scrollWidth}; ${wide.slice(0, 2).join(" || ")}`;
  }));
  expect(scroll, `${label}: horizontal page overflow${who}`).toBeLessThanOrEqual(inner);
  const violations = (await new AxeBuilder({ page }).analyze()).violations.map(v => `${v.id}: ${v.nodes.slice(0, 2).map(n => n.target.join(" ")).join(" | ")}`);
  expect(violations, `${label}: axe`).toEqual([]);
}

export class Stack {
  home = mkdtempSync(path.join(tmpdir(), "tr-workstation-"));
  be = 0; fe = 0;
  constructor(readonly ui: "unified" | "demo" | "legacy") {}
  get url() { return `http://127.0.0.1:${this.fe}`; }
  async start() {
    if (!this.be) { this.be = await freePort(); this.fe = await freePort(); }
    const r = cli(this.home, ["start", "--detach", "--ui", this.ui, "--frontend", "dev", "--backend-port", String(this.be), "--frontend-port", String(this.fe)]);
    expect(r.code, r.out).toBe(0);
    return r.out;
  }
  status() { return JSON.parse(cli(this.home, ["status", "--json"]).out); }
  stop() { return cli(this.home, ["stop"]); }
}

