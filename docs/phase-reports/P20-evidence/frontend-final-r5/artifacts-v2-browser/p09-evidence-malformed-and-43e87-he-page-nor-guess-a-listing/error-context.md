# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p09-evidence.spec.ts >> malformed and look-alike URLs neither crash the page nor guess a listing
- Location: tests/v2-browser/p09-evidence.spec.ts:404:5

# Error details

```
Error: expect(locator).toBeVisible() failed

Locator: getByText(/No listing matches “100%”/)
Expected: visible
Timeout: 5000ms
Error: element(s) not found

Call log:
  - Expect "toBeVisible" getByText(/No listing matches “100%”/) with timeout 5000ms
  - waiting for getByText(/No listing matches “100%”/)

```

```yaml
- text: "{\"detail\":{\"schema_version\":\"P20_V1\",\"code\":\"AMBIGUOUS_PATH\"}}"
```

# Test source

```ts
  307 |   await page.goto(`/compare?ids=${encodeURIComponent(FIVE.join(","))}`);
  308 |   const region = page.getByRole("region", { name: "Comparison table, scroll for all listings" });
  309 |   await expect(region.getByRole("columnheader")).toHaveCount(7);
  310 |   await region.evaluate(node => { node.scrollLeft = node.scrollWidth; });
  311 |   const box = await region.boundingBox(), label = await region.getByRole("rowheader", { name: /Composite score/ }).boundingBox();
  312 |   expect(label!.x).toBeGreaterThanOrEqual(box!.x - 1);
  313 |   expect(label!.x + label!.width).toBeLessThanOrEqual(box!.x + box!.width + 1);
  314 |   const header = await region.getByRole("columnheader", { name: "Metric" }).boundingBox();
  315 |   expect(header!.x).toBeGreaterThanOrEqual(box!.x - 1);
  316 |   expect(header!.x + header!.width).toBeLessThanOrEqual(box!.x + box!.width + 1);
  317 |   await expect(page.getByText(/metric names stay in view/)).toBeVisible();
  318 | });
  319 | 
  320 | test("an unavailable value explains itself inside its own cell", async ({ page }) => {
  321 |   await routes(page);
  322 |   await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  323 |   const row = page.getByRole("row", { name: /Composite score \(legacy_v1\)/ });
  324 |   await expect(row).toContainText("N/A");
  325 |   await expect(row).toContainText("does not reproduce from its factor rows");                 // the AAA cell: published composite not reproduced
  326 | });
  327 | 
  328 | test("few live regions are mounted on load, on both pages", async ({ page }) => {
  329 |   await routes(page);
  330 |   await page.goto("/stock/NSE%3AEEE");
  331 |   await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  332 |   expect(await page.locator("main [role=status], main [role=alert], main [aria-live]").count()).toBeLessThanOrEqual(2);
  333 |   await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  334 |   await expect(page.getByText(/Aligned period/)).toBeVisible();
  335 |   expect(await page.locator("main [role=status], main [role=alert], main [aria-live]").count()).toBeLessThanOrEqual(2);
  336 | });
  337 | 
  338 | test("a repeated identical message is cleared and announced again", async ({ page }) => {
  339 |   await routes(page);
  340 |   await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  341 |   const input = page.getByRole("combobox", { name: "Add a listing" });
  342 |   const status = page.locator("main p[role=status]");
  343 |   await input.fill("ZZZ"); await input.press("Enter");
  344 |   await expect(status).toHaveText("“ZZZ” is not in this generation.");
  345 |   await status.evaluate(node => { const seen: string[] = []; new MutationObserver(() => seen.push(node.textContent ?? "")).observe(node, { childList: true, characterData: true, subtree: true }); (window as unknown as { __seen: string[] }).__seen = seen; });
  346 |   await input.press("Enter");
  347 |   await expect.poll(() => page.evaluate(() => (window as unknown as { __seen: string[] }).__seen.includes("") )).toBe(true);
  348 |   await expect(status).toHaveText("“ZZZ” is not in this generation.");
  349 | });
  350 | 
  351 | test("malformed evidence JSON and a malformed leaderboard both leave a working Retry", async ({ page }) => {
  352 |   await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  353 |   await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  354 |   await page.route("**/api/v2/stocks/**", route => route.fulfill({ status: 200, contentType: "application/json", body: "{not json" }));
  355 |   await page.goto("/stock/NSE%3AEEE");
  356 |   await expect(page.getByText("Evidence unavailable", { exact: true })).toBeVisible();
  357 |   await expect(page.getByRole("button", { name: "Retry live evidence" })).toBeVisible();
  358 |   await page.unrouteAll({ behavior: "ignoreErrors" });
  359 |   await page.evaluate(() => localStorage.clear());          // otherwise the verified cached generation (correctly) takes over
  360 |   await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  361 |   await page.route("**/api/v2/serving/**", route => route.fulfill({ status: 200, contentType: "application/json", body: "{not json" }));
  362 |   await page.goto("/stock/NSE%3AEEE");
  363 |   await expect(page.getByText("Data unavailable", { exact: true })).toBeVisible();
  364 |   await expect(page.getByRole("button", { name: "Retry live source" })).toBeVisible();
  365 | });
  366 | 
  367 | test("out-of-order comparison responses never replace the newest selection", async ({ page }) => {
  368 |   let release126!: () => void;
  369 |   const hold126 = new Promise<void>(resolve => { release126 = resolve; });
  370 |   const sixtyThree = clone(fx.compare2); sixtyThree.data.aligned_period.sessions_requested = 63;
  371 |   await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  372 |   await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  373 |   await page.route("**/api/v2/compare**", async route => {
  374 |     const sessions = new URL(route.request().url()).searchParams.get("sessions");
  375 |     if (sessions === "126") { await hold126; return json(route, fx.compare2); }
  376 |     return json(route, sixtyThree);
  377 |   });
  378 |   await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  379 |   await page.getByRole("combobox", { name: "Window" }).selectOption("63");
  380 |   await expect(page.getByText(/of 63 requested/)).toBeVisible();
  381 |   release126();
  382 |   await page.waitForTimeout(300);
  383 |   await expect(page.getByText(/of 63 requested/)).toBeVisible();
  384 |   await expect(page.getByText(/of 126 requested/)).toHaveCount(0);
  385 | });
  386 | 
  387 | test("form controls meet the 3:1 non-text contrast requirement", async ({ page }) => {
  388 |   await routes(page);
  389 |   await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  390 |   await expect(page.getByRole("combobox", { name: "Window" })).toBeVisible();
  391 |   const ratios = await page.evaluate(() => {
  392 |     const channel = (value: number) => { const v = value / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  393 |     const luminance = (css: string) => { const [r, g, b] = css.match(/\d+(\.\d+)?/g)!.map(Number); return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b); };
  394 |     const background = (node: Element | null): string => { for (let n = node; n; n = n.parentElement) { const c = getComputedStyle(n).backgroundColor; if (c && !c.startsWith("rgba(0, 0, 0, 0")) return c; } return "rgb(8, 10, 15)"; };
  395 |     return Array.from(document.querySelectorAll("main input, main select, main button[type=submit]")).map(node => {
  396 |       const a = luminance(getComputedStyle(node).borderTopColor), b = luminance(background(node.parentElement));
  397 |       return { control: node.tagName, ratio: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) };
  398 |     });
  399 |   });
  400 |   expect(ratios.length).toBeGreaterThanOrEqual(3);
  401 |   for (const item of ratios) expect(item.ratio, item.control).toBeGreaterThanOrEqual(3);
  402 | });
  403 | 
  404 | test("malformed and look-alike URLs neither crash the page nor guess a listing", async ({ page }) => {
  405 |   await routes(page);
  406 |   await page.goto("/stock/100%25");
> 407 |   await expect(page.getByText(/No listing matches “100%”/)).toBeVisible();
      |                                                             ^ Error: expect(locator).toBeVisible() failed
  408 |   await page.goto("/stock/%EF%BC%A5EE");                                                        // fullwidth E: not an ASCII ticker
  409 |   await expect(seen(page, /No listing matches/)).toBeVisible();
  410 |   await expect(page.getByRole("heading", { name: "Score decomposition" })).toHaveCount(0);
  411 | });
  412 | 
  413 | // ---- second UX pass ------------------------------------------------------------------------------------
  414 | test("no ancestor of a live status region is aria-busy while it announces", async ({ page }) => {
  415 |   await routes(page);
  416 |   await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  417 |   await expect(page.getByText(/Aligned period/)).toBeVisible();
  418 |   const input = page.getByRole("combobox", { name: "Add a listing" });
  419 |   await input.fill("AAA"); await input.press("Enter");
  420 |   const status = page.locator("main p[role=status]");
  421 |   await expect(status).toContainText("AAA is already selected.");
  422 |   expect(await status.evaluate(node => { for (let n: Element | null = node; n; n = n.parentElement) if (n.getAttribute("aria-busy") === "true") return true; return false; })).toBe(false);
  423 |   await page.goto("/stock/NSE%3AEEE");
  424 |   await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  425 |   expect(await page.evaluate(() => Array.from(document.querySelectorAll("[aria-busy=true]")).length)).toBe(0);
  426 | });
  427 | 
  428 | test("an empty Add and a rights revocation are both announced", async ({ page }) => {
  429 |   await routes(page);
  430 |   await page.goto("/compare?ids=NSE%3AAAA%2CNSE%3ABBB");
  431 |   const status = page.locator("main p[role=status]");
  432 |   await expect(page.getByText(/Aligned period/)).toBeVisible();
  433 |   await page.getByRole("combobox", { name: "Add a listing" }).press("Enter");
  434 |   await expect(status).toHaveText("Enter a ticker or listing ID.");
  435 |   await page.evaluate(() => window.dispatchEvent(new StorageEvent("storage", { key: "trendradar.serving.P05_V1.rights-revoked.v1", newValue: "{}" })));
  436 |   await expect(status).toContainText("Data rights blocked");
  437 |   await expect(page.getByRole("table")).toHaveCount(0);
  438 | });
  439 | 
  440 | test("the sticky metric column cannot take over a 390px screen", async ({ page }) => {
  441 |   await page.setViewportSize({ width: 390, height: 900 });
  442 |   await routes(page);
  443 |   await page.goto(`/compare?ids=${encodeURIComponent(FIVE.join(","))}`);
  444 |   const region = page.getByRole("region", { name: "Comparison table, scroll for all listings" });
  445 |   await expect(region.getByRole("columnheader")).toHaveCount(7);
  446 |   const widest = await region.getByRole("rowheader").evaluateAll(nodes => Math.max(...nodes.map(node => node.getBoundingClientRect().width)));
  447 |   const regionWidth = (await region.boundingBox())!.width;
  448 |   expect(widest).toBeLessThanOrEqual(regionWidth * 0.45);
  449 | });
  450 | 
  451 | test("moving between aliases by clicking an in-app link never shows a mixed or error state, and the ribbon follows", async ({ page }) => {
  452 |   // Two listings share the ticker DUP, so /stock/DUP is an ambiguity list whose links change the alias client-side.
  453 |   const dup = clone(fx.leaderboard);
  454 |   for (const item of dup.data.items) if (item.listing_id === "NSE:AAA" || item.listing_id === "NSE:BBB") item.ticker = "DUP";
  455 |   let release!: () => void;
  456 |   const hold = new Promise<void>(resolve => { release = resolve; });
  457 |   await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  458 |   await page.route("**/api/v2/serving/**", route => json(route, dup));
  459 |   await page.route("**/api/v2/stocks/**", async route => {
  460 |     const id = decodeURIComponent(new URL(route.request().url()).pathname.split("/stocks/")[1].replace("/evidence", ""));
  461 |     if (id === "NSE:BBB") await hold;
  462 |     const body = clone(fx.evidence[id]);
  463 |     if (id === "NSE:AAA" || id === "NSE:BBB") body.data.identity.ticker = "DUP";
  464 |     return json(route, body);
  465 |   });
  466 |   await page.goto("/stock/DUP");
  467 |   await expect(seen(page, /matches 2 listings/)).toBeVisible();
  468 |   await expect(ribbon(page)).toContainText("Evidence: Not requested — listing not resolved");
  469 |   await page.getByRole("link", { name: /DUP · NSE:BBB/ }).click();
  470 |   await page.waitForTimeout(400);
  471 |   await expect(page.getByText(/No listing matches/)).toHaveCount(0);                          // no blank "not found" flash while loading
  472 |   await expect(page.getByText("Synthetic NSE:BBB")).toHaveCount(0);                           // nor the second stock's evidence before it exists
  473 |   await expect(ribbon(page)).not.toContainText("Evidence: Live");                              // the ribbon never claims live evidence that is not on screen
  474 |   release();
  475 |   await expect(page.getByText("Synthetic NSE:BBB").first()).toBeVisible();
  476 |   await expect(ribbon(page)).toContainText("Evidence: Live · synthetic fixture");
  477 | });
  478 | 
  479 | // ---- P09 acceptance gate: the page-level provenance ribbon must never imply live evidence it does not have ----
  480 | const ribbon = (page: Page) => page.getByRole("complementary", { name: "Data provenance" });
  481 | 
  482 | test("ribbon, banner and notices agree for live evidence, evidence failure, cached, stale, mismatch and rights-blocked states", async ({ page }) => {
  483 |   // 1. live evidence
  484 |   await routes(page);
  485 |   await page.goto("/stock/NSE%3AEEE");
  486 |   await expect(page.getByRole("heading", { name: "Score decomposition" })).toBeVisible();
  487 |   await expect(ribbon(page)).toContainText("Generation source: LIVE");
  488 |   await expect(ribbon(page)).toContainText("Evidence: Live · synthetic fixture");
  489 |   await expect(page.getByText("Live API · synthetic fixture", { exact: true })).toBeVisible();
  490 | 
  491 |   // 2. leaderboard succeeds but the evidence request fails: the ribbon must not say the evidence is live
  492 |   await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  493 |   await routes(page, { status: { evidence: 500 } });
  494 |   await page.goto("/stock/NSE%3AEEE");
  495 |   await expect(page.getByText("Evidence unavailable", { exact: true })).toBeVisible();
  496 |   await expect(ribbon(page)).toContainText("Generation source: LIVE");
  497 |   await expect(ribbon(page)).toContainText("Evidence: Unavailable");
  498 |   await expect(ribbon(page)).not.toContainText("Evidence: Live");
  499 |   await expect(page.getByText("Stock summary only")).toBeVisible();
  500 | 
  501 |   // 3. offline: verified cached evidence is labelled as not current in both places
  502 |   await page.unrouteAll({ behavior: "ignoreErrors" }); await page.evaluate(() => localStorage.clear());
  503 |   let failing = false;
  504 |   await page.route("**/api/v2/market/intelligence?**", route => json(route, {}, 503));
  505 |   await page.route("**/api/v2/serving/**", route => json(route, fx.leaderboard));
  506 |   await page.route("**/api/v2/stocks/**", route => failing ? json(route, {}, 500) : json(route, fx.evidence["NSE:EEE"]));
  507 |   await page.goto("/stock/NSE%3AEEE");
```