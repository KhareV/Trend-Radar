import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// P21: eleven cross-product journeys over REAL routes and the REAL FastAPI app on disposable synthetic data, at 390/768/1024/1440 px.
// Every journey also enforces what a rendering check cannot: no failed API call, no side-effecting method the journey did not intend,
// no request leaving loopback, no console error, no horizontal overflow and no automated accessibility violation.
const LOCAL = new Set(["127.0.0.1", "localhost"]);

function guard(page: Page, opts: { allowWrites?: RegExp; allowBad?: RegExp } = {}) {
  const bad: string[] = [], writes: string[] = [], external: string[] = [], errors: string[] = [], assistant: string[] = [], failedAssets: string[] = [];
  page.on("response", r => { const u = new URL(r.url()); if (u.pathname.startsWith("/api/") && r.status() >= 400 && !(opts.allowBad && opts.allowBad.test(`${r.status()} ${u.pathname}`))) bad.push(`${r.status()} ${u.pathname}`);
    // a failed NON-API resource (page chunk, prefetch, data file) is recorded with its URL so a console "Failed to load resource" is attributable instead of anonymous (J11 flake diagnosis)
    else if (!u.pathname.startsWith("/api/") && r.status() >= 400 && !(opts.allowBad && opts.allowBad.test(`${r.status()} ${u.pathname}`))) failedAssets.push(`${r.status()} ${r.request().method()} ${u.pathname}${u.search.slice(0, 60)} (${r.request().resourceType()})`); });
  page.on("request", r => { const u = new URL(r.url());
    if (!LOCAL.has(u.hostname)) external.push(r.url());
    if (u.pathname.startsWith("/api/") && !["GET", "HEAD"].includes(r.method()) && !(opts.allowWrites && opts.allowWrites.test(`${r.method()} ${u.pathname}`))) writes.push(`${r.method()} ${u.pathname}`);
    if (u.pathname.includes("/assistant")) assistant.push(u.pathname); });
  page.on("pageerror", e => errors.push(String(e).slice(0, 200)));
  page.on("console", m => { if (m.type() === "error" && !(opts.allowBad && /Failed to load resource/.test(m.text()))) errors.push(`${m.text().slice(0, 160)} @ ${m.location().url.replace(/^https?:\/\/[^/]+/, "").slice(0, 120)}`); });       // the failing resource's URL makes an anonymous console 404 attributable
  return { bad, writes, external, errors, assistant, failedAssets,
    expectClean() { expect({ bad, writes, external, errors, failedAssets }).toEqual({ bad: [], writes: [], external: [], errors: [], failedAssets: [] }); } };
}

async function noOverflowAndAxe(page: Page, label: string) {
  const [scroll, inner] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
  expect(scroll, `${label}: horizontal page overflow`).toBeLessThanOrEqual(inner);
  const violations = (await new AxeBuilder({ page }).analyze()).violations.map(v => `${v.id}: ${v.nodes.slice(0, 2).map(n => n.target.join(" ")).join(" | ")}`);
  expect(violations, `${label}: axe`).toEqual([]);
}

async function pinned(page: Page) {
  const ribbon = page.getByRole("complementary", { name: "Data provenance" });
  await expect(ribbon).toContainText(/Generation: [0-9a-f]{32}/, { timeout: 30_000 });             // the ribbon says "CHECKING … Unverified" until the live source answers
  const text = await ribbon.innerText();
  return { text, generation: text.match(/Generation: ([0-9a-f]{32})/)![1] };
}

test("J1 first-time user discovers a security (market → discover → examine)", async ({ page }) => {
  const g = guard(page);
  await page.goto("/");
  const ribbon = page.getByRole("complementary", { name: "Data provenance" });
  await expect(ribbon).toContainText("Source: LIVE · synthetic fixture");
  await expect(ribbon).toContainText("Market session: 2025-02-11");
  await expect(ribbon).toContainText("Coverage: 3/3 accounted · 3 eligible");
  await expect(ribbon).toContainText("Method: legacy_v1");
  const { generation } = await pinned(page);
  await expect(page.getByRole("heading", { name: "Market and sector intelligence" })).toBeVisible();
  // tiny samples are withheld, not displayed as if they were rates
  await expect(page.getByText("BELOW_MINIMUM_SAMPLE").first()).toBeVisible();
  await expect(page.getByText("This is a descriptive rule, not a forecast.")).toBeVisible();
  await expect(page.getByText("A Nifty 50 proxy is never labeled Nifty 500.")).toBeVisible();
  await noOverflowAndAxe(page, "J1 market");
  const table = page.getByRole("table", { name: /Synthetic listings from one complete generation/ });
  await expect(table.locator("tbody tr")).toHaveCount(3);
  await table.getByRole("button", { name: "AAA", exact: true }).click();
  await page.getByRole("link", { name: "Open full evidence" }).click();
  await expect(page).toHaveURL(/\/stock\/NSE%3AAAA/);
  await expect(page.getByRole("heading", { name: "Company research · AAA" })).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Data provenance" })).toContainText(generation);        // the same generation on every page
  await expect(page.getByText(`Issuer iss_a · selected listing NSE:AAA · generation ${generation}`)).toBeVisible();
  const decomposition = page.getByRole("region", { name: "Score decomposition" });
  await expect(decomposition).toBeVisible({ timeout: 30_000 });
  // missing is not zero: a missing factor is labelled as a DEFAULT stand-in (never "neutral": five of the ten defaults are 0), never shown as an observation
  await expect(decomposition).toContainText(/default stand-in/i);
  await expect(decomposition).not.toContainText(/neutral/i);
  await expect(decomposition).toContainText(/missing/i);
  // the backend says the published composite (60) is not reproduced by the factor rows (62.6); the page must say so
  await expect(page.getByText(/Score evidence mismatch/).first()).toBeVisible();
  await expect(page.getByRole("complementary", { name: "Data provenance" })).toContainText("score evidence mismatch");
  await noOverflowAndAxe(page, "J1 stock");
  g.expectClean();
});

test("J2 experienced researcher filters, screens and saves a screen (keyboard-operable, pinned to one generation)", async ({ page }) => {
  const g = guard(page, { allowWrites: /^POST \/api\/v2\/screening\/evaluate$/ });
  await page.goto("/");
  const { generation } = await pinned(page);
  const search = page.getByRole("searchbox", { name: "Search listings" });
  await search.fill("AA");
  const rows = page.getByRole("table", { name: /Synthetic listings from one complete generation/ }).locator("tbody tr");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("AAA");
  await search.fill("");
  await expect(rows).toHaveCount(3);
  const run = async (maxResults: string) => {
    await page.getByRole("spinbutton", { name: "Maximum results" }).fill(maxResults);
    const evaluated = page.waitForResponse(r => r.url().includes("/api/v2/screening/evaluate") && r.request().method() === "POST");
    await page.getByRole("button", { name: "Apply screen" }).click();
    const response = await evaluated;
    expect(response.status()).toBe(200);
    expect(JSON.stringify(await response.json())).toContain(generation);                                       // screen results come from the same pinned generation
  };
  await run("10000");
  await expect(page.getByText(/3 matches \(3 displayed\)/)).toBeVisible();
  await run("1");
  await expect(page.getByText(/3 matches \(1 displayed\)/)).toBeVisible();                                     // a restrictive limit visibly changes what is shown
  const shown = page.locator("#advanced-screener").getByRole("button", { name: /^Inspect / });
  await expect(shown).toHaveCount(1);
  await expect(shown.first()).toHaveText("Inspect CCC");                                                       // highest composite first, per the declared rank basis
  await page.getByRole("textbox", { name: "Screen name" }).fill("Journey screen");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "Saved" })).toContainText("Journey screen");
  await page.reload();
  await expect(page.getByRole("combobox", { name: "Saved" })).toContainText("Journey screen");                // saved on this device only
  expect(await page.evaluate(() => document.cookie)).toBe("");
  await noOverflowAndAxe(page, "J2");
  g.expectClean();
});

test("J3 financial and contextual investigator reads issuer evidence and its source rights", async ({ page }) => {
  const g = guard(page);
  await page.goto("/stock/NSE%3AAAA");
  await expect(page.getByRole("heading", { name: "Company research · AAA" })).toBeVisible();
  await expect(page.getByText(/Financial disclosures are issuer-level; prices are listing-level\./)).toBeVisible();
  await expect(page.getByText(/Financial and event evidence does not change legacy_v1\./)).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: /Issuer research ready; 6 facts, 3 events, as known/ })).toBeVisible({ timeout: 30_000 });
  for (const name of ["Financials", "Events", "Governance / Ownership", "Evidence"]) {
    await page.getByRole("tab", { name, exact: true }).click();
    await expect(page.getByRole("tab", { name, exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("tabpanel", { name })).toBeVisible();
  }
  await page.getByRole("tab", { name: "Financials", exact: true }).click();
  await expect(page.getByRole("tabpanel", { name: "Financials" })).toContainText(/consolidated|standalone/i);
  await noOverflowAndAxe(page, "J3 stock");
  await page.goto("/sources");
  await expect(page.getByRole("paragraph").filter({ hasText: "Showing 8 of 8 documents." })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("7 real candidate sources: 7 blocked for lack of recorded rights, none connected.")).toBeVisible();
  await expect(page.getByText(/Discovery is not authorisation/)).toBeVisible();
  await expect(page.getByText("Synthetic fixture", { exact: true }).first()).toBeVisible();
  await noOverflowAndAxe(page, "J3 sources");
  g.expectClean();                                                                                             // includes: no CONCURRENCY_LIMITED refusal of the page's own first-load reads (R-P21-01)
});

test("J4 user compares securities on one aligned period and generation", async ({ page }) => {
  const g = guard(page);
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByRole("status").filter({ hasText: "Comparison ready: 2 listings, 126 common sessions." })).toBeVisible();
  const { generation } = await pinned(page);
  await expect(page.getByText(/Aligned period 2024-08-20 to 2025-02-11 · 126 common sessions of 126 requested/)).toBeVisible();
  await expect(page.getByText(new RegExp(`Generation ${generation} · method legacy_v1 · price basis RECONSTRUCTED_AS_KNOWN`))).toBeVisible();
  await expect(page.getByText(/Nothing is highlighted as better/)).toBeVisible();
  await expect(page.getByText(/Not comparable — missing, unavailable or different period\/scope/).first()).toBeVisible();      // missing company facts are N/A with a reason, never zero
  await page.getByRole("combobox", { name: "Add a listing" }).fill("CCC");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: /Comparison ready: 3 listings/ })).toBeVisible();
  await page.getByRole("button", { name: "Remove AAA" }).click();
  await expect(page.getByRole("status").filter({ hasText: /Comparison ready: 2 listings/ })).toBeVisible();
  await noOverflowAndAxe(page, "J4");
  g.expectClean();
});

test("J5 user creates and inspects a watchlist (local only, nothing sent)", async ({ page }) => {
  const g = guard(page);
  await page.goto("/monitor");
  await expect(page.getByText("Server features are OFF in this browser.")).toBeVisible();
  await page.getByRole("textbox", { name: "New watchlist name" }).fill("Journey list");
  await page.getByRole("button", { name: "Create watchlist" }).click();
  await expect(page.getByRole("combobox", { name: "Watchlist" })).toContainText("Journey list");
  const add = page.getByRole("combobox", { name: "Add a stock (ticker or listing ID)" });
  await add.fill("AAA");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("region", { name: "Watchlists" })).toContainText("Added NSE:AAA.");
  await expect(page.getByRole("region", { name: "Watchlists" })).toContainText("Journey list (1)");
  await page.reload();
  await expect(page.getByRole("combobox", { name: "Watchlist" })).toContainText("Journey list (1)");
  await page.getByRole("combobox", { name: "Watchlist" }).selectOption({ label: "Journey list (1)" });
  // rendered entry content, NOT the <datalist> options that also list every NSE:… id inside that region (textContent matches those)
  await expect(page.getByRole("region", { name: "Watchlists" }).locator("li, tr").filter({ hasText: "NSE:AAA" }).first()).toBeVisible();
  const stored = await page.evaluate(() => Object.entries(localStorage).filter(([k]) => k.startsWith("trendradar.monitor")).map(([, v]) => v).join("\n"));
  expect(stored).toContain("NSE:AAA");
  expect(stored).not.toContain("NSE:BBB");                                                                   // the right listing, not merely "something"
  await noOverflowAndAxe(page, "J5");
  g.expectClean();                                                                                             // no side effect: no POST/PUT/DELETE to the server
});

test("J6 user reviews catalysts and monitoring evidence only after consenting to server features", async ({ page }) => {
  const g = guard(page, { allowWrites: /^(POST|PUT) \/api\/v2\/monitor\// });
  const monitorCalls: string[] = [];
  page.on("request", r => { const u = new URL(r.url()); if (u.pathname.startsWith("/api/v2/monitor")) monitorCalls.push(`${r.method()} ${u.pathname}`); });
  await page.goto("/monitor");
  await expect(page.getByText("Server features are OFF in this browser.")).toBeVisible();
  await page.getByRole("textbox", { name: "New watchlist name" }).fill("Catalyst list");
  await page.getByRole("button", { name: "Create watchlist" }).click();
  await page.getByRole("combobox", { name: "Add a stock (ticker or listing ID)" }).fill("AAA");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("region", { name: "Watchlists" })).toContainText("Added NSE:AAA.");
  await page.waitForTimeout(500);
  expect(monitorCalls.filter(c => !c.startsWith("GET /api/v2/monitor/capabilities")), "before consent only an anonymous status check may be sent").toEqual([]);
  await page.getByRole("checkbox", { name: /I agree to send listing identifiers and rule parameters/ }).check();
  await expect(page.getByText("Server features are OFF in this browser.")).toBeHidden({ timeout: 30_000 });
  // after consent the server is asked about exactly the listing the user saved, nothing else
  await expect.poll(() => monitorCalls.some(c => c.startsWith("GET /api/v2/monitor/catalysts")), { timeout: 30_000 }).toBe(true);
  await expect.poll(() => monitorCalls.some(c => c === "POST /api/v2/monitor/digest"), { timeout: 30_000 }).toBe(true);
  const catalysts = page.locator("main");
  await expect(catalysts.getByRole("heading", { name: "Catalyst calendar" })).toBeVisible();
  // a dated catalyst row from the fixture, or the truthful empty state; never a blank panel (the fixture date ages out, so both are accepted)
  await expect(catalysts.getByText(/quarterly results|No dated catalysts are published for these stocks/).first()).toBeVisible({ timeout: 30_000 });
  // R-P21-14 regression: the digest for a watched issuer with relationship edges must be built, not "unavailable"
  await expect(catalysts.getByRole("heading", { name: /What changed since your last visit/ })).toBeVisible();
  await expect(catalysts.getByText("The monitoring service is unavailable. Nothing from the server is shown.")).toHaveCount(0);
  await expect(catalysts.getByText(/No new, comparable changes since then|Nothing could be reported|Why it concerns you:/).first()).toBeVisible({ timeout: 30_000 });
  await noOverflowAndAxe(page, "J6");
  g.expectClean();
});

test("J7 user examines a historical replay with point-in-time membership", async ({ page }) => {
  const g = guard(page, { allowWrites: /^POST \/api\/v2\/replay\/replay$/ });      // the replay query carries a body, so it is a POST; it is the only write-shaped call permitted
  await page.goto("/replay");
  await expect(page.getByText(/empirical use blocked \(no licensed historical source\)/)).toBeVisible({ timeout: 30_000 });
  const universe = async (date: string) => {
    await page.getByRole("textbox", { name: "Decision date (India)" }).fill(date);
    await page.getByRole("button", { name: "Replay this moment" }).click();
    const result = page.getByRole("region", { name: "Replay result" });
    await expect(result).toContainText(new RegExp(`cutoff ${date}T`), { timeout: 60_000 });
    return result;
  };
  const later = await universe("2025-03-03");
  await expect(later).toContainText("Empirical use: blocked");
  await expect(later).toContainText("No survivorship-bias-free, empirically validated or forecasting claim is made by this replay.");
  await expect(page.getByText("Five clocks").first()).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "lst_reuse2", exact: true })).toBeVisible();                                    // a reused ticker is a member only since 2024-10-07 …
  await universe("2024-06-03");
  await expect(page.getByText("Members known by the cutoff and effective on the decision session").first()).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "lst_reuse2", exact: true })).toHaveCount(0);                                 // … and is absent at an earlier decision date
  await expect(page.getByRole("rowheader", { name: "lst_aaa", exact: true })).toBeVisible();
  await noOverflowAndAxe(page, "J7");
  g.expectClean();
});

test("J8 user evaluates an experimental research result and it stays synthetic, single-use and UNVERIFIED", async ({ page }) => {
  const g = guard(page);
  await page.goto("/research");
  await expect(page.getByTestId("synthetic-banner").first()).toContainText("SYNTHETIC_EXAMPLE");
  await expect(page.locator("#lab-status")).toContainText("1 experiment registered", { timeout: 60_000 });
  await page.locator("#lab-open-select").selectOption({ index: 1 });
  await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.getByTestId("flow-state")).toContainText("test evaluated", { timeout: 60_000 });
  await expect(page.getByTestId("validity").locator("strong")).toHaveText("VALID");          // exact: a substring match would also pass for INVALID
  await expect(page.getByTestId("claims-sentence")).toContainText("No claim of alpha, future returns");
  await expect(page.getByRole("button", { name: "Run held-out test (already used)" })).toBeDisabled();           // the held-out window cannot be reused
  await expect(page.getByText(/empirical use blocked/).first()).toBeVisible();
  await noOverflowAndAxe(page, "J8");
  g.expectClean();
});

test("J9 user works without AI: no assistant route, link, request or capability", async ({ page, request }) => {
  const g = guard(page, { allowBad: /^404 \/ask/ });
  for (const path of ["/ask", "/candidates", "/event-studies"]) expect((await request.get(path)).status(), path).toBe(404);
  await page.goto("/");
  await expect(page.getByRole("link", { name: /^Ask/ })).toHaveCount(0);
  await page.getByRole("table", { name: /Synthetic listings from one complete generation/ }).getByRole("button", { name: "AAA", exact: true }).click();
  await page.getByRole("link", { name: "Open full evidence" }).click();
  await expect(page.getByRole("heading", { name: "Company research · AAA" })).toBeVisible();
  await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  await expect(page.getByRole("status").filter({ hasText: /Comparison ready/ })).toBeVisible();
  for (const path of ["/api/v2/assistant/capabilities", "/api/v2/assistant/usage"]) {
    const r = await request.get(path);
    expect(r.status(), path).toBe(403);
    expect((await r.json()).detail).toEqual({ schema_version: "P19_V1", code: "ASSISTANT_DISABLED" });          // the exact refusal, not just "not 200" (a 500 would also have passed that)
  }
  expect(g.assistant, "no assistant request from any product page").toEqual([]);
  const bodyText = await page.locator("body").innerText();
  expect(bodyText).not.toMatch(/\bAsk TrendRadar\b/);
});

test("J10 provider/API outage is explicit: NO_DATA when cold, a labelled offline copy when warm, never LIVE, and recovery on retry", async ({ page }) => {
  const g = guard(page, { allowBad: /.*/ });
  const ribbon = page.getByRole("complementary", { name: "Data provenance" });
  // 1. cold outage: nothing has ever been cached on this device
  await page.route("**/api/v2/**", route => route.abort("connectionrefused"));
  await page.goto("/stock/NSE%3AAAA");
  await expect(ribbon).toContainText("Generation source: NO_DATA", { timeout: 30_000 });
  await expect(ribbon).not.toContainText("LIVE");
  await expect(page.getByRole("region", { name: "Score decomposition" })).toHaveCount(0);                      // no score is invented without evidence
  await expect(page.getByRole("button", { name: /Retry/ }).first()).toBeVisible();
  await noOverflowAndAxe(page, "J10 cold outage");
  // 2. recovery
  await page.unroute("**/api/v2/**");
  await page.getByRole("button", { name: /Retry/ }).first().click();
  await expect(ribbon).toContainText("LIVE", { timeout: 60_000 });
  await expect(page.getByRole("status").filter({ hasText: /Issuer research ready/ })).toBeVisible({ timeout: 60_000 });
  // 3. warm outage: a verified copy is shown, labelled not current, without company context
  await page.route("**/api/v2/**", route => route.abort("connectionrefused"));
  await page.reload();
  await expect(ribbon).toContainText("Generation source: STALE_CACHE", { timeout: 30_000 });
  await expect(ribbon).toContainText("Offline cached copy — not current");
  await expect(ribbon).not.toContainText("LIVE");
  await expect(page.getByText(/Offline · verified cached evidence \(not current\)/).first()).toBeVisible();
  await expect(page.getByText(/Company context is absent from offline snapshots and unavailable without live, rights-cleared issuer evidence\./).first()).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: /Issuer research ready/ })).toHaveCount(0);         // nothing contextual is invented while offline
  expect(await page.locator("main").innerText()).not.toMatch(/Source: LIVE/);
  await noOverflowAndAxe(page, "J10 warm outage");
  // 4. recovery again
  await page.unroute("**/api/v2/**");
  await page.getByRole("button", { name: "Retry live evidence" }).first().click();
  await expect(ribbon).toContainText("LIVE", { timeout: 60_000 });
  await expect(ribbon).not.toContainText("STALE_CACHE");
  expect(g.external).toEqual([]);
});

test("J11 keyboard-only user reaches content, navigates and operates a form without a pointer", async ({ page }) => {
  const g = guard(page);
  await page.goto("/");
  await expect(page.getByRole("complementary", { name: "Data provenance" })).toBeVisible();
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  const ring = async () => page.evaluate(() => { const s = getComputedStyle(document.activeElement as Element); return (s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0) || s.boxShadow !== "none"; });
  const label = () => page.evaluate(() => { const e = document.activeElement as HTMLElement; return `${e.tagName}|${(e.textContent || "").trim()}|${e.getAttribute("href") || ""}`; });
  await page.keyboard.press("Tab");
  expect(await label()).toBe("A|Skip to main content|#main-content");
  expect(await ring(), "visible focus indicator on the skip link").toBe(true);
  await page.keyboard.press("Enter");
  expect(await page.evaluate(() => document.activeElement?.id), "activating the skip link moves focus to the main landmark").toBe("main-content");
  // from the top again, Tab to the Compare link and follow it with Enter (no page.goto)
  await page.evaluate(() => { (document.activeElement as HTMLElement).blur(); window.scrollTo(0, 0); });
  let reached = false;
  for (let i = 0; i < 80 && !reached; i++) { await page.keyboard.press("Tab"); reached = (await label()).startsWith("A|Compare|/compare"); }
  expect(reached, "Compare link reachable by Tab").toBe(true);
  expect(await ring(), "visible focus indicator on a nav link").toBe(true);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/compare/);
  // build a comparison with the keyboard alone
  const add = page.getByRole("combobox", { name: "Add a listing" });
  await expect(add).toBeVisible();
  for (const ticker of ["AAA", "BBB"]) {
    await add.focus();
    await page.keyboard.type(ticker);
    await page.keyboard.press("Tab");
    expect(await label()).toBe("BUTTON|Add|");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("button", { name: `Remove ${ticker}` })).toBeVisible();      // wait for THIS add to land before typing the next ticker (no race with the async clear)
    await expect(add).toHaveValue("");
  }
  await expect(page.getByRole("status").filter({ hasText: /Comparison ready: 2 listings/ })).toBeVisible({ timeout: 30_000 });
  await add.focus();
  await page.keyboard.type("CCC"); await page.keyboard.press("Tab"); await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Remove CCC" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: /Comparison ready: 3 listings/ })).toBeVisible();
  await noOverflowAndAxe(page, "J11");
  g.expectClean();
});

const REFLOW_ROUTES = ["/", "/stock/NSE%3AAAA", "/compare?ids=NSE%3AAAA%2CNSE%3ABBB", "/watchlist", "/monitor", "/sources", "/replay", "/research", "/sectors", "/relationships", "/docs", "/ops"];

test("reflow: no route needs horizontal page scrolling (WCAG 1.4.10; also run at 320 px by the w320 project)", async ({ page }) => {
  const g = guard(page, { allowBad: /.*/ });
  const wide: string[] = [];
  for (const route of REFLOW_ROUTES) {
    await page.goto(route);
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(800);
    const [scroll, inner] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
    if (scroll > inner) wide.push(`${route}: ${scroll} > ${inner}`);
    // clipping can hide overflow from scrollWidth: any visible element sticking out of the viewport that no scrolling ancestor contains is a failure too
    const stuck = await page.evaluate(() => {
      const W = window.innerWidth, out: string[] = [];
      for (const el of Array.from(document.body.querySelectorAll("*"))) {
        if (el.closest("nav, .sr-only, [class*='sr-only']")) continue;
        const r = el.getBoundingClientRect(), s = getComputedStyle(el);
        if (r.width === 0 || r.height === 0 || s.visibility === "hidden" || s.display === "none" || s.position === "fixed" || r.right <= W + 1) continue;
        let a = el.parentElement, contained = false;
        while (a && a !== document.body) { const o = getComputedStyle(a).overflowX; if (o === "auto" || o === "scroll" || o === "hidden" || o === "clip") { contained = true; break; } a = a.parentElement; }
        if (!contained) out.push(`${el.tagName.toLowerCase()}.${String(el.className).split(" ")[0]} right=${Math.round(r.right)}`);
      }
      return out.slice(0, 3);
    });
    if (stuck.length) wide.push(`${route}: ${stuck.join("; ")}`);
  }
  expect(wide).toEqual([]);
  expect(g.external).toEqual([]);
});
