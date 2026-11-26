import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
let k: Json, c: Json;
const roots: string[] = [];
test.beforeAll(async () => {
  const run = async (script: string, file: string) => {
    const root = await mkdtemp(join(tmpdir(), "tr-p11-browser-"));
    roots.push(root);
    execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", [script, root], { encoding: "utf8", env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
    return JSON.parse(await readFile(join(root, file), "utf8"));
  };
  k = await run("tests/v2/build_knowledge_fixture.py", "p11.json");
  c = await run("tests/v2/build_context_fixture.py", "p10.json");
});
test.afterAll(async () => { for (const root of roots) await rm(root, { recursive: true, force: true }); });

const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const ERR = (code: string) => ({ detail: { schema_version: "P11_V1", code } });

interface Options { facts?: (url: URL) => Json; events?: (url: URL) => Json; history?: (url: URL) => Json; historyStatus?: () => number; factsStatus?: number; eventsStatus?: number; abort?: boolean; hold?: Promise<void> }
async function routes(page: Page, options: Options = {}) {
  const requests: { facts: URL[]; events: URL[]; history: URL[] } = { facts: [], events: [], history: [] };
  await page.route("**/api/v2/context/sources", route => json(route, c.sources));
  await page.route("**/api/v2/context/documents**", route => json(route, c.documents_page1));
  await page.route("**/api/v2/finance/facts?**", async route => {
    const url = new URL(route.request().url()); requests.facts.push(url);
    if (options.hold) await options.hold;
    if (options.abort) return route.abort();
    if (options.factsStatus) return json(route, ERR(options.factsStatus === 403 ? "CONTEXT_DISABLED" : "KNOWLEDGE_NOT_ACTIVE"), options.factsStatus);
    if (options.facts) return json(route, options.facts(url));
    const instant = url.searchParams.get("as_known_at");
    return json(route, instant ? { ...k.facts_early, as_known_at: instant } : k.facts);
  });
  await page.route("**/api/v2/finance/facts/*/revisions**", route => { const url = new URL(route.request().url()); requests.history.push(url); const status = options.historyStatus?.() ?? 200; return json(route, status === 200 ? options.history ? options.history(url) : k.history : ERR("KNOWLEDGE_NOT_ACTIVE"), status); });
  await page.route("**/api/v2/context/events?**", async route => {
    const url = new URL(route.request().url()); requests.events.push(url);
    if (options.abort) return route.abort();
    if (options.eventsStatus) return json(route, ERR(options.eventsStatus === 403 ? "CONTEXT_DISABLED" : "KNOWLEDGE_NOT_ACTIVE"), options.eventsStatus);
    if (options.events) return json(route, options.events(url));
    const instant = url.searchParams.get("as_of");
    return json(route, instant ? { ...k.events_before, as_of: instant } : k.events);
  });
  return requests;
}
async function axeSerious(page: Page) {
  const result = await new AxeBuilder({ page }).analyze();
  return result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }));
}
const noOverflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const panel = (page: Page) => page.getByRole("region", { name: "Financial facts and events (fixture)" });
const fact = (page: Page, concept: string, period: RegExp) => panel(page).getByRole("listitem").filter({ has: page.getByRole("heading", { level: 4, name: concept }) }).filter({ hasText: period });
const eventCard = (page: Page, type: string) => panel(page).getByRole("listitem").filter({ has: page.getByRole("heading", { level: 4, name: type }) });

for (const width of [390, 768, 1024, 1440]) {
  test(`facts and events are complete, honest and accessible at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 }); await page.emulateMedia({ reducedMotion: "reduce" });
    await routes(page);
    await page.goto("/sources");
    await expect(panel(page).getByText(/6 of 6 facts known as of/)).toBeVisible();
    const revenue = fact(page, "Revenue from operations", /2026-07-01 to 2026-09-30/);
    await expect(revenue).toContainText("1,240 crores INR");
    await expect(revenue).toContainText("= 12,400,000,000 INR");
    await expect(revenue).toContainText("revision 2");
    await expect(revenue).toContainText("Company: iss_a");
    await expect(revenue).toContainText("consolidated");
    const zero = fact(page, "EBITDA", /2026-07-01 to 2026-09-30/);
    await expect(zero).toContainText("a reported zero");
    await expect(zero).toContainText("Reported");
    const missing = fact(page, "EBITDA", /2025-07-01 to 2025-09-30/);
    await expect(missing).toContainText("Not reported by this document");                                       // a dash is not a zero
    await expect(missing).not.toContainText("a reported zero");
    await expect(fact(page, "Net profit attributable to owners", /2026-07-01/)).toContainText("−12.25 crores INR");   // an accounting negative
    // the dividend cluster: one official report and one news report that disagree
    const official = eventCard(page, "capital allocation").filter({ hasText: "official source" }).filter({ hasText: "one of 2 reports" });
    const news = eventCard(page, "capital allocation").filter({ hasText: "news report" });
    await expect(official).toContainText("one of 2 reports of the same event");
    await expect(official).toContainText("sources disagree");
    await expect(official).toContainText("Confirmed by the filing");
    await expect(news).toContainText("Contested: sources disagree");
    await expect(news).not.toContainText("Confirmed by the filing");
    await expect(news).toContainText("Contradicted by 1 other claim; both are kept.");
    const merger = eventCard(page, "merger acquisition");
    await expect(merger).toContainText("iss_a, iss_b");
    await expect(merger).toContainText("Inference (not stated by the source)");                                   // two issuers: nobody is attributed as the claimant
    await expect(eventCard(page, "capital allocation").filter({ hasText: "None could be confirmed" })).toContainText("Ambiguous: more than one company fits");
    expect(await noOverflow(page)).toBe(true);
    expect(await axeSerious(page)).toEqual([]);
  });
}

test("the known-as-of control asks the server for that instant in UTC and shows what was known then", async ({ page }) => {
  const requests = await routes(page);
  await page.goto("/sources");
  await expect(fact(page, "Revenue from operations", /2026-07-01/)).toContainText("1,240 crores INR");
  await panel(page).getByLabel("Known as of (UTC)").fill("2026-11-02T12:00");
  await expect(fact(page, "Revenue from operations", /2026-07-01/)).toContainText("1,250.5 crores INR");
  await expect(fact(page, "Revenue from operations", /2026-07-01/)).toContainText("revision 1");
  expect(requests.facts.at(-1)?.searchParams.get("as_known_at")).toBe("2026-11-02T12:00:00.000Z");
  expect(requests.events.at(-1)?.searchParams.get("as_of")).toBe("2026-11-02T12:00:00.000Z");
  await expect(panel(page).getByText(/1 of 1 reports, 1 distinct events/)).toBeVisible();
  await expect(eventCard(page, "capital allocation")).toHaveCount(0);                      // the later reports did not exist yet
  await panel(page).getByRole("button", { name: "Show latest" }).click();
  await expect(panel(page).getByRole("heading", { name: "Financial facts and events (fixture)" })).toBeFocused();
  await expect(fact(page, "Revenue from operations", /2026-07-01/)).toContainText("revision 2");
  expect(requests.facts.at(-1)?.searchParams.has("as_known_at")).toBe(false);
});

test("revision history and the exact evidence passage are available and inert", async ({ page }) => {
  const dialogs: string[] = [];
  page.on("dialog", dialog => { dialogs.push(dialog.message()); void dialog.dismiss(); });
  const hostile = clone(k.facts);
  hostile.facts[0].evidence.passage = "<img src=x onerror=alert(1)><script>window.__pwned=1</script> Revenue | 1,250.50";
  hostile.facts[0].raw_label = "<b>bold label</b>";
  await routes(page, { facts: () => hostile });
  await page.goto("/sources");
  const first = panel(page).getByRole("listitem").first();
  await first.getByText("Evidence in the source document").click();
  await expect(first).toContainText("<img src=x onerror=alert(1)><script>window.__pwned=1</script>");              // visible as literal characters
  expect(await panel(page).locator("img, script, b").count()).toBe(0);
  expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
  expect(dialogs).toEqual([]);
  await routes(page);
  await page.reload();
  const revenue = fact(page, "Revenue from operations", /2026-07-01/);
  await revenue.getByText(/Revision history as known at/).click();
  await expect(revenue.getByText(/Revision 1:/)).toContainText("1,250.5 crores INR");
  await expect(revenue.getByText(/Revision 2:/)).toContainText("(latest known)");
});

test("history for another fact or a future vintage is never shown under the selected heading", async ({ page }) => {
  const wrong = clone(k.history);
  wrong.fact_id = "fact_other";
  wrong.revisions.forEach((r: Json) => { r.fact_id = "fact_other"; });
  await routes(page, { history: () => wrong });
  await page.goto("/sources");
  const revenue = fact(page, "Revenue from operations", /2026-07-01/);
  await revenue.getByText(/Revision history as known at/).click();
  await expect(revenue.getByRole("alert")).toContainText("history could not be loaded");
  await expect(revenue.getByText(/Revision 1:/)).toHaveCount(0);
});

test("history discloses withheld revisions and explains an empty accessible history", async ({ page }) => {
  const hidden = { ...k.history, revisions: [], withheld: 2 };
  await routes(page, { history: () => hidden });
  await page.goto("/sources");
  const revenue = fact(page, "Revenue from operations", /2026-07-01/);
  await revenue.getByText(/Revision history as known at/).click();
  await expect(revenue.getByText("2 earlier revisions are withheld because the evidence is not currently accessible.")).toBeVisible();
  await expect(revenue.getByText("No accessible revisions can be shown.")).toBeVisible();
  await expect(revenue.getByText(/Revision 1:/)).toHaveCount(0);
});

test("a failed history request can be retried after the store recovers", async ({ page }) => {
  let available = false;
  const requests = await routes(page, { historyStatus: () => available ? 200 : 503 });
  await page.goto("/sources");
  const revenue = fact(page, "Revenue from operations", /2026-07-01/);
  await revenue.getByText(/Revision history as known at/).click();
  await expect(revenue.getByRole("alert")).toContainText("history could not be loaded");
  expect(requests.history).toHaveLength(1);
  available = true;
  await revenue.getByRole("button", { name: "Retry history" }).click();
  await expect(revenue.getByText(/Revision 2:/)).toContainText("(latest known)");
  await expect(revenue.getByRole("button", { name: "Refresh history" })).toBeFocused();
  expect(requests.history).toHaveLength(2);
});

test("a response for a different as-known instant is refused", async ({ page }) => {
  await routes(page, { facts: () => k.facts, events: () => k.events });
  await page.goto("/sources");
  await expect(panel(page).getByText(/6 of 6 facts/)).toBeVisible();
  await panel(page).getByLabel("Known as of (UTC)").fill("2026-11-02T12:00");
  await expect(panel(page).getByRole("alert").first()).toContainText("failed validation and was discarded");
  await expect(panel(page).getByText(/6 of 6 facts/)).toHaveCount(0);
});

test("source refresh rechecks knowledge rights and removes passages that have become withheld", async ({ page }) => {
  let revoked = false;
  await routes(page, { facts: () => revoked ? k.facts_excerpt_revoked : k.facts, events: () => revoked ? k.events_excerpt_revoked : k.events });
  await page.goto("/sources");
  await expect(panel(page).getByText(/6 of 6 facts/)).toBeVisible();
  revoked = true;
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(panel(page).getByText(/6 facts are withheld/)).toBeVisible();
  await expect(panel(page).getByText("Revenue from operations")).toHaveCount(0);
});

test("an unreachable server, a disabled API, a store outage and an invalid response are distinct and recoverable", async ({ page }) => {
  await routes(page, { abort: true });
  await page.goto("/sources");
  await expect(panel(page).getByRole("alert").first()).toContainText("cannot be reached");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { factsStatus: 403, eventsStatus: 403 });
  await panel(page).getByRole("button", { name: "Retry" }).first().click();
  await expect(panel(page).getByRole("alert").first()).toContainText("disabled on this server (default-deny)");
  await expect(panel(page).getByRole("listitem")).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { factsStatus: 503, eventsStatus: 503 });
  await panel(page).getByRole("button", { name: "Retry" }).first().click();
  await expect(panel(page).getByRole("alert").first()).toContainText("store is unavailable. Nothing is shown. (KNOWLEDGE_NOT_ACTIVE)");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { facts: () => ({ schema_version: "P11_V1", facts: [] }), events: () => ({ nope: true }) });
  await panel(page).getByRole("button", { name: "Retry" }).first().click();
  await expect(panel(page).getByRole("alert").first()).toContainText("failed validation and was discarded");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page);
  await panel(page).getByRole("button", { name: "Retry" }).first().click();
  await expect(panel(page).getByRole("alert")).toHaveCount(0);
  await expect(panel(page).getByText(/6 of 6 facts/)).toBeVisible();
  await expect(panel(page).getByRole("heading", { name: "Financial facts and events (fixture)" })).toBeFocused();
});

test("withheld evidence is reported as withheld, not as absent or as zero", async ({ page }) => {
  await routes(page, { facts: () => k.facts_excerpt_revoked, events: () => k.events_excerpt_revoked });
  await page.goto("/sources");
  await expect(panel(page).getByText(/6 facts are withheld because their evidence is not currently accessible/)).toBeVisible();
  await expect(panel(page).getByText(/\d+ of \d+ reports, \d+ distinct events/)).toBeVisible();
  await expect(panel(page).getByRole("heading", { level: 5, name: "Claims" })).toHaveCount(0);                                               // an event without shown evidence has no claims
});

test("a slow earlier response never overwrites the latest selection, and the history belongs to its selection", async ({ page }) => {
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/v2/context/sources", route => json(route, c.sources));
  await page.route("**/api/v2/context/documents**", route => json(route, c.documents_page1));
  await page.route("**/api/v2/context/events?**", route => { const instant = new URL(route.request().url()).searchParams.get("as_of"); return json(route, instant ? { ...k.events_before, as_of: instant } : k.events); });
  await page.route("**/api/v2/finance/facts/*/revisions**", route => json(route, k.history));
  await page.route("**/api/v2/finance/facts?**", async route => {
    const url = new URL(route.request().url());
    if (url.searchParams.get("as_known_at") === "2026-11-02T12:00:00.000Z") { await hold; return json(route, k.facts); }       // the first change of date is slow, and its (wrong, latest) answer is stale by then
    const instant = url.searchParams.get("as_known_at");
    return json(route, instant ? { ...k.facts_early, as_known_at: instant } : k.facts);
  });
  await page.goto("/sources");
  await expect(fact(page, "Revenue from operations", /2026-07-01/)).toContainText("revision 2");
  await panel(page).getByLabel("Known as of (UTC)").fill("2026-11-02T12:00");
  await panel(page).getByLabel("Known as of (UTC)").fill("2026-11-02T12:30");
  await expect(fact(page, "Revenue from operations", /2026-07-01/)).toContainText("revision 1");
  release();
  await page.waitForTimeout(300);
  await expect(fact(page, "Revenue from operations", /2026-07-01/)).toContainText("revision 1");           // the stale 'latest' response was ignored
});

test("keyboard users can set the date, choose a concept and open the evidence", async ({ page }) => {
  const requests = await routes(page);
  await page.goto("/sources");
  await expect(panel(page).getByText(/6 of 6 facts/)).toBeVisible();
  await panel(page).getByLabel("Concept").focus();
  await expect(panel(page).getByLabel("Concept")).toBeFocused();
  await panel(page).getByLabel("Concept").selectOption("revenue");
  await expect.poll(() => requests.facts.at(-1)?.searchParams.get("concept")).toBe("revenue");
  const summary = panel(page).getByText("Evidence in the source document").first();
  await summary.focus();
  await page.keyboard.press("Enter");
  await expect(panel(page).getByText(/Passage \(plain text\)/).first()).toBeVisible();
});

test("an invalid date is rejected before any request and the list is not silently replaced", async ({ page }) => {
  const requests = await routes(page);
  await page.goto("/sources");
  await expect(panel(page).getByText(/6 of 6 facts/)).toBeVisible();
  const before = requests.facts.length;
  await panel(page).getByLabel("Known as of (UTC)").evaluate((input: HTMLInputElement) => { const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!; set.call(input, "garbage"); input.dispatchEvent(new Event("input", { bubbles: true })); });
  expect(requests.facts.length).toBe(before);
});

test("320px reflow and 200% text with spacing overrides lose no content", async ({ page }) => {
  await routes(page);
  await page.setViewportSize({ width: 320, height: 256 });
  await page.goto("/sources");
  await expect(panel(page).getByText(/6 of 6 facts/)).toBeVisible();
  for (const summary of await panel(page).locator("details > summary").all()) await summary.click();
  expect(await noOverflow(page)).toBe(true);
  await page.addStyleTag({ content: "html{font-size:200% !important} *{line-height:1.5 !important;letter-spacing:0.12em !important;word-spacing:0.16em !important} p{margin-bottom:2em !important}" });
  await page.setViewportSize({ width: 640, height: 512 });
  expect(await noOverflow(page)).toBe(true);
  await expect(panel(page).getByLabel("Known as of (UTC)")).toBeVisible();
  expect(await axeSerious(page)).toEqual([]);
});
