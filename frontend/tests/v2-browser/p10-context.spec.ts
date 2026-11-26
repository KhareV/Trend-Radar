import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
let fx: Json;
let root = "";
test.beforeAll(async () => {
  root = await mkdtemp(join(tmpdir(), "tr-p10-browser-"));
  execFileSync(process.env.TR_P05_TEST_PYTHON ?? "../backend/.venv312/bin/python", ["tests/v2/build_context_fixture.py", root], { encoding: "utf8", env: { ...process.env, PYTHONPATH: "../backend", AUTO_SCAN_ON_STARTUP: "false", DISABLE_SCHEDULER: "1", PYTHONDONTWRITEBYTECODE: "1" } });
  fx = JSON.parse(await readFile(join(root, "p10.json"), "utf8"));
});
test.afterAll(async () => { if (root) await rm(root, { recursive: true, force: true }); });

const json = (route: Route, body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const DENIED = { detail: { schema_version: "P10_V1", code: "CONTEXT_DISABLED" } };

interface Options { sources?: Json; documents?: (url: URL) => Json; sourcesStatus?: number; documentsStatus?: number; documentsCode?: string; abort?: boolean; hold?: Promise<void> }
async function routes(page: Page, options: Options = {}) {
  const requests: URL[] = [];
  await page.route("**/api/v2/context/sources", route => {
    if (options.abort) return route.abort();
    return options.sourcesStatus ? json(route, options.sourcesStatus === 403 ? DENIED : { detail: { schema_version: "P10_V1", code: "CONTEXT_STORE_UNAVAILABLE" } }, options.sourcesStatus) : json(route, options.sources ?? fx.sources);
  });
  await page.route("**/api/v2/context/documents**", async route => {
    const url = new URL(route.request().url());
    requests.push(url);
    if (options.hold) await options.hold;
    if (options.abort) return route.abort();
    if (options.documentsStatus) return json(route, { detail: { schema_version: "P10_V1", code: options.documentsCode ?? "CONTEXT_STORE_UNAVAILABLE" } }, options.documentsStatus);
    if (options.documents) return json(route, options.documents(url));
    if (url.searchParams.get("cursor")) return json(route, fx.documents_page2);
    const wanted = url.searchParams.get("source_id"), type = url.searchParams.get("source_type");
    if (wanted || type) {
      const documents = fx.documents.documents.filter((d: Json) => (!wanted || d.source_id === wanted) && (!type || d.source_type === type));
      return json(route, { ...fx.documents, documents, total: documents.length, next_cursor: null });
    }
    return json(route, fx.documents_page1);
  });
  return requests;
}
async function axeSerious(page: Page) {
  const result = await new AxeBuilder({ page }).analyze();
  return result.violations.filter(v => v.impact === "critical" || v.impact === "serious").map(v => ({ id: v.id, targets: v.nodes.map(n => n.target.join(" ")) }));
}
const noOverflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
// The persistent sr-only status mirrors visible messages; assertions about what a sighted user sees target the visible paragraph.
const showing = (page: Page, text: string | RegExp) => page.locator("main p:not(.sr-only)").filter({ hasText: text });
const ribbon = (page: Page) => page.getByRole("complementary", { name: "Data provenance" });
const card = (page: Page, name: string) => page.getByRole("listitem").filter({ has: page.getByRole("heading", { level: 3, name }) });

async function clippedOrOverlapping(page: Page) {
  return page.evaluate(() => {
    const scroller = (node: Element | null) => { for (let n = node; n && n !== document.body; n = n.parentElement) { const o = getComputedStyle(n).overflowX; if (o === "auto" || o === "scroll") return true; } return false; };
    const nodes = Array.from(document.querySelectorAll("main h1, main h2, main h3, main h4, main p, main button, main label, main summary, main select, main dt, main dd, aside[aria-label='Data provenance'] span, nav[aria-label='Primary'] a")).filter(node => {
      const style = getComputedStyle(node), box = node.getBoundingClientRect(), panel = node.closest("details");
      return !node.closest(".sr-only") && style.visibility !== "hidden" && style.display !== "none" && box.width > 0 && box.height > 0 && !scroller(node) && !(panel && !panel.open && !node.closest("summary"));
    });
    const bad: string[] = [];
    const name = (node: Element) => `${node.tagName}:${(node.textContent ?? "").trim().slice(0, 40)}`;
    for (const node of nodes) { const box = node.getBoundingClientRect(); if (box.right > window.innerWidth + 1 || box.left < -1) bad.push(`${name(node)} offscreen`); }
    const blocks = nodes.filter(node => !node.matches("span"));
    for (let a = 0; a < blocks.length; a++) for (let b = a + 1; b < blocks.length; b++) {
      const x = blocks[a], y = blocks[b];
      if (x.contains(y) || y.contains(x)) continue;
      const p = x.getBoundingClientRect(), q = y.getBoundingClientRect();
      if (Math.min(p.right, q.right) - Math.max(p.left, q.left) > 2 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 2) bad.push(`${name(x)} overlaps ${name(y)}`);
    }
    return bad;
  });
}

for (const width of [390, 768, 1024, 1440]) {
  test(`sources page is complete, honest and accessible at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 }); await page.emulateMedia({ reducedMotion: "reduce" });
    await routes(page);
    await page.goto("/sources");
    await expect(page.getByRole("heading", { level: 1, name: "Data sources and rights" })).toBeVisible();
    await expect(ribbon(page)).toContainText("Context sources API · synthetic fixtures only");
    await expect(ribbon(page)).toContainText("Live · synthetic fixture API · store active");
    await expect(ribbon(page)).toContainText("Market data: not used on this page");
    await expect(page.getByRole("region", { name: "Summary" })).toContainText("7 real candidate sources: 7 blocked for lack of recorded rights, none connected.");
    await expect(page.getByRole("region", { name: "Summary" })).toContainText("4 can run, 1 disabled or not configured");
    const real = page.getByRole("region", { name: /Real candidate sources/ });
    await expect(real.getByRole("listitem")).toHaveCount(7);
    await expect(real.getByText("Blocked: no rights recorded")).toHaveCount(7);
    await expect(real.getByText("Real candidate (not connected)")).toHaveCount(7);
    await expect(page.getByRole("link", { name: "Sources" })).toHaveAttribute("href", "/sources");
    const news = card(page, "Synthetic licensed news (requires a fixture key)");
    await expect(news).toContainText("Not configured");
    await expect(news).toContainText("Required and missing");
    const macro = card(page, "Synthetic official macro releases");
    await expect(macro).toContainText("failed (CONNECTION)");
    await expect(macro).toContainText("Never completed");
    await expect(macro).toContainText(/Documents stored\s*None/);
    const filings = card(page, "Synthetic corporate filings");
    await expect(filings).toContainText("FUTURE_PUBLICATION");
    await filings.getByText(/Rights by operation/).click();
    const table = filings.getByRole("table");
    await expect(table.getByRole("row", { name: /redistribute text Denied explicit denial/ })).toBeVisible();
    await expect(table.getByRole("row", { name: /derived data text Denied unknown rights/ })).toBeVisible();
    await expect(table.getByRole("row", { name: /ingest metadata Allowed granted/ })).toBeVisible();
    await expect(real.getByText("What the owner must establish before any use").first()).toBeVisible();
    expect(await noOverflow(page)).toBe(true);
    expect(await axeSerious(page)).toEqual([]);
  });
}

test("document metadata shows every clock, revisions and company matches, and never a body", async ({ page }) => {
  await routes(page);
  await page.goto("/sources");
  await expect(showing(page, "Showing 3 of 7 documents")).toBeVisible();
  await page.getByRole("button", { name: "Load more" }).click();
  await expect(showing(page, "Showing 6 of 7 documents")).toBeVisible();
  const docs = page.getByRole("region", { name: "Collected document metadata" });
  await expect(docs.getByRole("heading", { level: 3 })).toHaveCount(6);
  const multi = docs.getByRole("listitem").filter({ hasText: "Title filing-2" });
  await expect(multi).toContainText("Names more than one company");
  await expect(multi).toContainText("confirmed as iss_a");
  await expect(multi).toContainText("confirmed as iss_b");
  await expect(multi).toContainText("not matched to any company");
  await expect(multi).toContainText("Published by the source");
  await expect(multi).toContainText("First seen by this system");
  await expect(multi).toContainText("Available to this system from");
  await expect(docs.getByText("Superseded by a correction")).toBeVisible();
  await expect(docs.getByText("Scope, currency or unit not stated")).toBeVisible();
  await expect(docs.getByText(/Full text is never shown here/)).toBeVisible();
});

test("markup in a document is shown as inert text and nothing executes", async ({ page }) => {
  const dialogs: string[] = [];
  page.on("dialog", dialog => { dialogs.push(dialog.message()); void dialog.dismiss(); });
  await routes(page, { documents: () => fx.documents });
  await page.goto("/sources");
  const item = page.getByRole("listitem").filter({ hasText: "Title filing-2" });
  await expect(item).toContainText("Results: <img src=x onerror=alert(1)> bold done.");   // visible as literal characters
  expect(await page.locator("main img").count()).toBe(0);                                      // no element was created from it
  expect(await page.locator("[onerror]").count()).toBe(0);
  expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
  expect(dialogs).toEqual([]);
  await expect(item).toContainText("Active markup was present and ignored");
  await expect(item).toContainText("Source link (shown as text; this page does not open it)");
  expect(await item.locator("a").count()).toBe(0);                                              // untrusted URLs are never rendered as links
});

test("a titled document cannot inject markup through its title or company names", async ({ page }) => {
  const hostile = clone(fx.documents);
  hostile.documents[0].title = "<script>window.__pwned = 1</script><b>Bold?</b>";
  hostile.documents[0].issuer_links = [{ ref_kind: "COMPANY_NAME", ref_value: "<img src=x onerror=alert(2)>", resolution: "UNRESOLVED", issuer_id: null, instrument_id: null, listing_id: null, note: null }];
  await routes(page, { documents: () => hostile });
  await page.goto("/sources");
  await expect(page.getByRole("heading", { level: 3, name: "<script>window.__pwned = 1</script><b>Bold?</b>" })).toBeVisible();
  expect(await page.locator("main b, main img").count()).toBe(0);
  expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
});

test("a disabled context API shows nothing and says why", async ({ page }) => {
  await routes(page, { sourcesStatus: 403, documentsStatus: 503 });
  await page.goto("/sources");
  await expect(page.getByRole("alert").first()).toContainText("Context sources are disabled on this server (default-deny). Nothing is shown. (CONTEXT_DISABLED)");
  await expect(page.getByRole("heading", { level: 3 })).toHaveCount(0);
  await expect(ribbon(page)).toContainText("Not available · disabled (CONTEXT_DISABLED)");
  await expect(ribbon(page)).not.toContainText("Live");
  expect(await axeSerious(page)).toEqual([]);
});

test("an unreachable server, an invalid response and a store outage are distinct, and retry recovers", async ({ page }) => {
  await routes(page, { abort: true });
  await page.goto("/sources");
  await expect(page.getByRole("alert").first()).toContainText("cannot be reached, and nothing is read from a browser cache");
  await expect(page.getByText("Showing")).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { sources: { schema_version: "P10_V1", sources: [] } });
  await page.getByRole("button", { name: "Retry" }).first().click();
  await expect(page.getByRole("alert").first()).toContainText("response failed validation and was discarded");
  await expect(page.getByRole("region", { name: "Summary" })).toHaveCount(0);                    // no source status is shown from a rejected response
  await expect(page.getByRole("region", { name: /Synthetic fixture sources|Real candidate sources/ })).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { sourcesStatus: 503 });
  await page.getByRole("button", { name: "Retry" }).first().click();
  await expect(page.getByRole("alert").first()).toContainText("context store is unavailable. Nothing is shown. (CONTEXT_STORE_UNAVAILABLE)");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page);
  await page.getByRole("button", { name: "Retry" }).first().click();
  await expect(page.getByRole("region", { name: "Summary" })).toBeVisible();
  await expect(ribbon(page)).toContainText("Live · synthetic fixture API");
  await expect(page.locator("main").getByRole("alert")).toHaveCount(0);                            // (the framework's own route announcer is outside <main>)
});

test("a failed refresh removes the earlier live view instead of leaving it on screen", async ({ page }) => {
  await routes(page);
  await page.goto("/sources");
  await expect(page.getByRole("region", { name: "Summary" })).toBeVisible();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { sourcesStatus: 503, documentsStatus: 503 });
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(page.getByRole("alert").first()).toBeVisible();
  await expect(page.getByRole("region", { name: "Summary" })).toHaveCount(0);
  await expect(ribbon(page)).toContainText("Not available");
  await expect(ribbon(page)).not.toContainText("Live");
});

test("withdrawn display rights show a withheld count, not the documents", async ({ page }) => {
  await routes(page, { documents: () => ({ ...fx.documents_display_revoked, withheld: 7 }) });                  // seven tombstones (withdrawn documents) and nothing displayable
  await page.goto("/sources");
  await expect(page.getByText("7 documents are withheld because their display rights are not currently granted or were withdrawn.")).toBeVisible();
  await expect(page.getByRole("region", { name: "Collected document metadata" }).getByRole("heading", { level: 3 })).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { documents: () => fx.documents_excerpt_revoked });
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(showing(page, "Showing 7 of 7 documents")).toBeVisible();
  await expect(page.getByText(/Excerpt \(plain text\)/)).toHaveCount(0);
  await expect(page.getByText("Board approved")).toHaveCount(0);
});

test("an uninitialised store is reported as such, exactly as the real server answers, with no invented coverage", async ({ page }) => {
  await routes(page, { sources: fx.sources_empty, documentsStatus: 503, documentsCode: "CONTEXT_STORE_NOT_ACTIVE" });
  await page.goto("/sources");
  await expect(page.getByRole("region", { name: "Summary" })).toContainText("Store: not initialised");
  await expect(page.getByText("Never run").first()).toBeVisible();
  await expect(page.locator("main").getByRole("alert")).toContainText("not been initialised or was rolled back");
  await expect(ribbon(page)).toContainText("Sources live · documents not available (CONTEXT_STORE_NOT_ACTIVE)");
  await expect(ribbon(page)).not.toContainText("Live ·");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { sources: fx.sources_empty, documents: () => ({ ...fx.documents, documents: [], total: 0, withheld: 0, withheld_on_page: 0, next_cursor: null }) });
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(page.getByText("No documents match. Nothing has been ingested for this selection.")).toBeVisible();
  await expect(ribbon(page)).toContainText("Live · synthetic fixture API · store not initialised");
});

test("filters request the server by source and type, and a slow earlier response never overwrites the latest", async ({ page }) => {
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  const requests = await routes(page);
  await page.goto("/sources");
  await expect(showing(page, "Showing 3 of 7 documents")).toBeVisible();
  await page.getByRole("combobox", { name: /^Source/ }).selectOption("synthetic_financial_reports");
  await expect(showing(page, "Showing 2 of 2 documents")).toBeVisible();
  expect(requests.at(-1)?.searchParams.get("source_id")).toBe("synthetic_financial_reports");
  await page.getByRole("combobox", { name: /^Document type/ }).selectOption("OWNERSHIP_GOVERNANCE");
  await expect(page.getByText(/No documents match/)).toBeVisible();                              // the combination has no rows; the earlier selection's rows are gone
  await page.unrouteAll({ behavior: "ignoreErrors" });
  const late = clone(fx.documents_page1);
  await page.route("**/api/v2/context/sources", route => json(route, fx.sources));
  let calls = 0;
  await page.route("**/api/v2/context/documents**", async route => {
    const n = ++calls;
    if (n === 1) { await hold; return json(route, { ...late, total: 99 }); }                      // the first, slow response
    return json(route, { ...fx.documents, documents: fx.documents.documents.slice(0, 1), total: 1, next_cursor: null });
  });
  await page.reload();
  await page.getByRole("combobox", { name: /^Source/ }).selectOption("synthetic_filings");
  await expect(showing(page, "Showing 1 of 1 documents")).toBeVisible();
  release();
  await page.waitForTimeout(300);
  await expect(showing(page, "Showing 1 of 1 documents")).toBeVisible();                        // still the latest request's result
  await expect(page.getByText(/of 99 documents/)).toHaveCount(0);
});

test("keyboard users can reach every control and open the rights table", async ({ page }) => {
  await routes(page);
  await page.goto("/sources");
  await expect(page.getByRole("region", { name: "Summary" })).toBeVisible();
  await page.getByRole("button", { name: "Refresh" }).focus();
  await page.keyboard.press("Tab");
  const summary = page.getByText(/Rights by operation/).first();
  await summary.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("table").first()).toBeVisible();
  await page.getByRole("combobox", { name: /^Source/ }).focus();
  await expect(page.getByRole("combobox", { name: /^Source/ })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("combobox", { name: /^Document type/ })).toBeFocused();
});

test("320px reflow and 200% text with spacing overrides lose no content", async ({ page }) => {
  await routes(page);
  await page.setViewportSize({ width: 320, height: 256 });
  await page.goto("/sources");
  await expect(page.getByRole("region", { name: "Summary" })).toBeVisible();
  for (const summary of await page.locator("main details > summary").all()) await summary.click();
  expect(await noOverflow(page)).toBe(true);
  expect(await clippedOrOverlapping(page)).toEqual([]);
  await page.addStyleTag({ content: "html{font-size:200% !important} *{line-height:1.5 !important;letter-spacing:0.12em !important;word-spacing:0.16em !important} p{margin-bottom:2em !important}" });
  await page.setViewportSize({ width: 640, height: 512 });
  expect(await noOverflow(page)).toBe(true);
  expect(await clippedOrOverlapping(page)).toEqual([]);
  await expect(page.getByRole("button", { name: "Refresh" })).toBeVisible();
  expect(await axeSerious(page)).toEqual([]);
});

test("a page whose rows are all withheld still offers the next page, and withheld counts accumulate", async ({ page }) => {
  const first = { ...fx.documents_display_revoked, total: 7, withheld: 0, withheld_on_page: 3, next_cursor: "page2", documents: [] };
  const second = { ...fx.documents_page2, withheld_on_page: 2, next_cursor: null, total: 7 };
  await routes(page, { documents: url => url.searchParams.get("cursor") ? second : first });
  await page.goto("/sources");
  await expect(page.getByText(/No displayable documents on this page \(3 withheld/)).toBeVisible();
  await page.getByRole("button", { name: "Load more" }).click();
  await expect(showing(page, /Showing 3 of 7 documents.*5 left out for rights on the pages loaded/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Load more" })).toHaveCount(0);
});

test("a failed Load more keeps what was shown, says so, and can be retried", async ({ page }) => {
  let failing = true;
  await routes(page, { documents: url => url.searchParams.get("cursor") ? (failing ? null : fx.documents_page2) : fx.documents_page1 });
  await page.route("**/api/v2/context/documents?*cursor=*", route => failing ? json(route, { detail: { schema_version: "P10_V1", code: "CONTEXT_STORE_UNAVAILABLE" } }, 503) : route.fallback());
  await page.goto("/sources");
  await expect(showing(page, "Showing 3 of 7 documents")).toBeVisible();
  await page.getByRole("button", { name: "Load more" }).click();
  await expect(page.locator("main").getByRole("alert")).toContainText("context store is unavailable");
  await expect(showing(page, "Showing 3 of 7 documents")).toBeVisible();
  failing = false;
  await page.getByRole("button", { name: "Retry documents" }).click();
  await expect(showing(page, "Showing 6 of 7 documents")).toBeVisible();
  await expect(page.locator("main").getByRole("alert")).toHaveCount(0);
});

test("the ribbon reports both requests: documents failing or sources failing alone is never shown as live", async ({ page }) => {
  await routes(page, { documentsStatus: 503 });
  await page.goto("/sources");
  await expect(ribbon(page)).toContainText("Sources live · documents not available (CONTEXT_STORE_UNAVAILABLE)");
  await expect(ribbon(page)).not.toContainText("Live ·");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { sourcesStatus: 503 });
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(ribbon(page)).toContainText("Sources not available (CONTEXT_STORE_UNAVAILABLE) · documents live");
});

test("focus and announcements follow explicit actions", async ({ page }) => {
  await routes(page);
  await page.goto("/sources");
  const status = page.locator("main").getByRole("status");
  await expect(status).toHaveText("Showing 3 of 7 documents.");
  await page.getByRole("button", { name: "Load more" }).click();
  await expect(status).toHaveText("Showing 6 of 7 documents.");
  await expect(page.getByRole("heading", { level: 3, name: /Title/ }).nth(3)).toBeFocused();                 // the first newly loaded document
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { sourcesStatus: 503, documentsStatus: 503 });
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();                                       // the focused button disappeared; focus did not fall to <body>
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { documents: () => ({ ...fx.documents, documents: [], total: 0, withheld: 0, withheld_on_page: 0, next_cursor: null }) });
  await page.getByRole("button", { name: "Retry" }).first().click();
  await expect(status).toHaveText("No documents match.");
});

test("tab order runs from Refresh through the rights tables to the filters", async ({ page }) => {
  await routes(page);
  await page.goto("/sources");
  await page.getByRole("button", { name: "Refresh" }).focus();
  await page.keyboard.press("Tab");
  await expect(page.getByText(/Rights by operation/).first()).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("table").first()).toBeVisible();
});

test("a slow Load more response never lands after the filter has changed", async ({ page }) => {
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await routes(page);
  await page.route("**/api/v2/context/documents?*cursor=*", async route => { await hold; return json(route, fx.documents_page2); });
  await page.goto("/sources");
  await expect(showing(page, "Showing 3 of 7 documents")).toBeVisible();
  await page.getByRole("button", { name: "Load more" }).click();
  await page.getByRole("combobox", { name: /^Source/ }).selectOption("synthetic_financial_reports");
  await expect(showing(page, "Showing 2 of 2 documents")).toBeVisible();
  release();
  await page.waitForTimeout(300);
  await expect(showing(page, "Showing 2 of 2 documents")).toBeVisible();
  await expect(page.getByRole("heading", { level: 3, name: "Title filing-3" })).toHaveCount(0);
});

test("an untitled document gets a heading, and a selected filter keeps its option after a failed refresh", async ({ page }) => {
  const body = clone(fx.documents_page1);
  body.documents[0].title = "";
  await routes(page, { documents: () => body });
  await page.goto("/sources");
  await expect(page.getByRole("heading", { level: 3, name: "Untitled document" })).toBeVisible();
  await page.getByRole("combobox", { name: /^Source/ }).selectOption("synthetic_filings");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { sourcesStatus: 503, documents: () => body });
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(page.getByRole("combobox", { name: /^Source/ })).toHaveValue("synthetic_filings");
  expect(await page.getByRole("heading", { level: 3 }).evaluateAll(nodes => nodes.filter(n => !(n.textContent ?? "").trim()).length)).toBe(0);
});

test("focus lands on the alert after a failed Load more and on the button when a page adds nothing", async ({ page }) => {
  let mode: "fail" | "empty" = "fail";
  await routes(page);
  await page.route("**/api/v2/context/documents?*cursor=*", route => mode === "fail"
    ? json(route, { detail: { schema_version: "P10_V1", code: "CONTEXT_STORE_UNAVAILABLE" } }, 503)
    : json(route, { ...fx.documents_page2, documents: [], withheld_on_page: 3, next_cursor: "more" }));
  await page.goto("/sources");
  await expect(showing(page, "Showing 3 of 7 documents")).toBeVisible();
  await page.getByRole("button", { name: "Load more" }).click();
  await expect(page.locator("main").getByRole("alert")).toBeFocused();
  mode = "empty";
  await page.getByRole("button", { name: "Retry documents" }).click();
  await expect(page.getByRole("button", { name: "Load more" })).toBeFocused();
});

test("the ribbon reads Checking while a refresh is in flight and never Live until both requests settle", async ({ page }) => {
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await routes(page);
  await page.goto("/sources");
  await expect(ribbon(page)).toContainText("Live · synthetic fixture API");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await routes(page, { hold });
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(ribbon(page)).toContainText("Status: Checking…");
  await expect(ribbon(page)).not.toContainText("Live ·");
  release();
  await expect(ribbon(page)).toContainText("Live · synthetic fixture API");
});

test("the facts-and-events panel is absent, and never requests anything, unless its own flag is on", async ({ page }) => {
  const requested: string[] = [];
  page.on("request", request => { if (/\/api\/v2\/(finance|context\/events)/.test(request.url())) requested.push(request.url()); });
  await routes(page);
  await page.goto("/sources");
  await expect(page.getByRole("region", { name: "Summary" })).toBeVisible();
  await expect(page.getByRole("region", { name: /Financial facts and events/ })).toHaveCount(0);
  await page.waitForTimeout(300);
  expect(requested).toEqual([]);
});
