# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p15-replay.spec.ts >> layout and accessibility at 1024px: no page overflow, no axe violations in every state
- Location: tests/v2-replay-browser/p15-replay.spec.ts:225:7

# Error details

```
Test timeout of 45000ms exceeded.
```

```
Error: page.evaluate: Test timeout of 45000ms exceeded.
 Please check out https://github.com/dequelabs/axe-core-npm/blob/develop/packages/playwright/error-handling.md
```

# Test source

```ts
  134 |     await expect(page.getByRole("region", { name: "Factor table" })).toHaveCount(0);
  135 |   }
  136 | });
  137 | 
  138 | test("licensed, complete inputs are described as permitted by rights but never validated", async ({ page }) => {
  139 |   await backend(page, { "POST /replay": { body: fx.replay_licensed_valid } }); await open(page); await ask(page); await run(page);
  140 |   await expect(page.getByTestId("validity")).toContainText("valid pit replay");
  141 |   await expect(page.getByTestId("validity")).toContainText("permitted by rights, not validated");
  142 |   await expect(page.getByText(/not a validation of any method and not a forecast/)).toBeVisible();
  143 |   await expect(page.getByRole("region", { name: "Clocks", exact: true })).not.toContainText("holidays are not verified");
  144 | });
  145 | 
  146 | test("server failures are named truthfully and nothing stale is shown", async ({ page }) => {
  147 |   const cases: [Override, RegExp][] = [
  148 |     [{ status: 422, body: error("NAIVE_INSTANT") }, /has no timezone/], [{ status: 422, body: error("AS_OF_AFTER_ARCHIVE_TIME") }, /after the archive time/], [{ status: 503, body: error("ARCHIVE_NOT_ACTIVE") }, /archive is not active/],
  149 |     [{ status: 403, body: error("REPLAY_DISABLED") }, /not enabled on this server/], [{ status: 500, body: "oops" }, /replay service is unavailable/], [{ body: { schema_version: "P15_REPLAY_V1", nonsense: true } }, /did not match its contract/],
  150 |   ];
  151 |   for (const [override, text] of cases) {
  152 |     await page.unroute("**/api/v2/replay/**").catch(() => undefined);
  153 |     await backend(page, { "POST /replay": override }); await open(page); await ask(page); await run(page);
  154 |     await expect(page.locator("#ask [role=alert], main [role=alert]").first()).toContainText(text);
  155 |     await expect(page.locator("#result-h")).toHaveCount(0);
  156 |   }
  157 | });
  158 | 
  159 | test("the archive being unreachable or empty disables the form with a reason", async ({ page }) => {
  160 |   await backend(page, { "GET /capabilities": { status: 503, body: error("ARCHIVE_NOT_ACTIVE") } });
  161 |   await page.goto("/replay");
  162 |   await expect(page.locator("#archive").getByRole("alert")).toContainText(/archive is not active/);
  163 |   await expect(page.getByRole("button", { name: "Replay this moment" })).toBeDisabled();
  164 |   await page.unroute("**/api/v2/replay/**");
  165 |   const empty = clone(fx.capabilities); empty.datasets = []; empty.coverage = { sessions: null, universes: [] };
  166 |   await backend(page, { "GET /capabilities": { body: empty } });
  167 |   await page.goto("/replay");
  168 |   await expect(page.getByText("The archive is empty. Nothing can be replayed.")).toBeVisible();
  169 | });
  170 | 
  171 | test("offline: the form says it needs the server and never sends", async ({ page, context }) => {
  172 |   const seen = await backend(page); await open(page); await ask(page);
  173 |   await context.setOffline(true);
  174 |   await expect(page.getByRole("button", { name: "Replay this moment" })).toBeDisabled();
  175 |   await expect(page.getByText("Offline: the replay needs the server.")).toBeVisible();
  176 |   expect(seen.filter(s => s.path === "/replay")).toHaveLength(0);
  177 |   await context.setOffline(false);
  178 | });
  179 | 
  180 | test("the form refuses bad input before it sends anything", async ({ page }) => {
  181 |   const seen = await backend(page); await open(page);
  182 |   await run(page);
  183 |   await expect(page.locator("#ask [role=alert]")).toContainText("Enter a valid date and time.");
  184 |   await ask(page);
  185 |   await page.getByLabel(/Realized outcome horizon/).fill("999");
  186 |   await run(page);
  187 |   await expect(page.locator("#ask [role=alert]")).toContainText("from 1 to 252");
  188 |   await page.getByLabel(/Realized outcome horizon/).fill("");
  189 |   await page.getByLabel(/Use the archive as it stood/).check();
  190 |   await run(page);
  191 |   await expect(page.locator("#ask [role=alert]")).toContainText("earlier archive state");
  192 |   expect(seen.filter(s => s.path === "/replay")).toHaveLength(0);
  193 |   await page.getByLabel("Archive date (India)").fill(fx.dates.decision_date);
  194 |   await run(page);
  195 |   expect(seen.find(s => s.path === "/replay")!.body.archive_as_of).toMatch(/T18:29:00.000Z$/);               // 23:59 IST
  196 | });
  197 | 
  198 | test("dataset integrity checks report success and failure and move no data", async ({ page }) => {
  199 |   const priceBars = fx.capabilities.datasets.find((d: Json) => d.kind === "PRICE_BARS" && d.vintage === "bars-v1").dataset_id;
  200 |   const seen = await backend(page);
  201 |   await open(page);
  202 |   await page.getByRole("button", { name: /^Verify price bars bars-v1/ }).click();
  203 |   await expect(page.getByText(/every partition matches its recorded hash/)).toBeAttached();
  204 |   expect(seen.every(s => s.method === "GET" || s.path === "/replay")).toBe(true);
  205 |   await page.unroute("**/api/v2/replay/**");
  206 |   await backend(page, { [`GET /datasets/${priceBars}/verify`]: { body: fx.verify_corrupt } });
  207 |   await page.reload();
  208 |   await expect(page.locator("#archive")).toContainText("immutable dataset");
  209 |   await page.getByRole("button", { name: /^Verify price bars bars-v1/ }).click();
  210 |   await expect(page.getByText(/FAILED/)).toBeAttached();
  211 | });
  212 | 
  213 | test("keyboard only: the whole flow is reachable and the result is announced", async ({ page }) => {
  214 |   await backend(page); await open(page);
  215 |   await page.getByLabel("Decision date (India)").focus();
  216 |   await page.keyboard.type(fx.dates.decision_date.split("-").reverse().join(""));                             // dd mm yyyy segments of a date input
  217 |   await page.getByLabel("Time (India Standard Time)").focus();
  218 |   await page.keyboard.press("Tab"); await page.keyboard.press("Tab"); await page.keyboard.press("Tab");
  219 |   await page.getByRole("button", { name: "Replay this moment" }).focus();
  220 |   await page.keyboard.press("Enter");
  221 |   await expect(page.getByRole("heading", { name: "Replay result" })).toBeFocused();
  222 | });
  223 | 
  224 | for (const width of [320, 390, 768, 1024, 1440]) {
  225 |   test(`layout and accessibility at ${width}px: no page overflow, no axe violations in every state`, async ({ page }) => {
  226 |     await page.setViewportSize({ width, height: 900 });
  227 |     await backend(page); await open(page); await ask(page);
  228 |     await page.getByLabel(/Realized outcome horizon/).fill("5"); await page.getByLabel(/Include financial vintages/).check();
  229 |     const noOverflow = async () => expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  230 |     await noOverflow();
  231 |     expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  232 |     await run(page); await expect(page.locator("#outcome")).toBeVisible();
  233 |     await noOverflow();
> 234 |     expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
      |             ^ Error: page.evaluate: Test timeout of 45000ms exceeded.
  235 |     await page.unroute("**/api/v2/replay/**");
  236 |     await backend(page, { "POST /replay": { body: fx.replay_unreproducible } });
  237 |     await run(page); await expect(page.getByTestId("validity")).toContainText("unreproducible");
  238 |     await noOverflow();
  239 |     expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  240 |   });
  241 | }
  242 | 
  243 | test("gaps are named for what they are: a partial result is not described as 'nothing reconstructed'", async ({ page }) => {
  244 |   const partial = clone(fx.replay_recompute); partial.validity = "PARTIAL"; partial.gaps = [{ kind: "UNIVERSE_MEMBERSHIP", reason: "INACTIVE_COVERAGE_NOT_DECLARED" }];
  245 |   await backend(page, { "POST /replay": { body: partial } }); await open(page); await ask(page); await run(page);
  246 |   await expect(page.getByRole("group", { name: "Gaps" })).toContainText("Gaps in this reconstruction");
  247 |   await expect(page.getByRole("group", { name: "Gaps" })).toContainText("inactive coverage not declared");
  248 |   await expect(page.getByText("Why nothing could be reconstructed")).toHaveCount(0);
  249 |   await expect(page.locator("#provenance")).toContainText("synthetic only");
  250 | });
  251 | 
  252 | test("every result says what it was asked for, and a blocked result shows no dataset identifiers", async ({ page }) => {
  253 |   await backend(page, { "POST /replay": { body: fx.replay_rights_blocked } }); await open(page); await ask(page); await run(page);
  254 |   await expect(page.getByTestId("asked")).toContainText(fx.replay_rights_blocked.as_of_utc);
  255 |   await expect(page.getByTestId("asked")).toContainText("U_FIXTURE");
  256 |   await page.getByText("Datasets and hashes behind this replay").click();
  257 |   await expect(page.locator("#provenance")).toContainText("not shown while the right to use them is not in force");
  258 |   await expect(page.locator("#provenance")).not.toContainText(/ds_[0-9a-f]{24}/);
  259 | });
  260 | 
  261 | test("the same question run twice is announced and focused both times, and edited inputs are flagged against the old result", async ({ page }) => {
  262 |   await backend(page); await open(page); await ask(page);
  263 |   await run(page);
  264 |   await expect(page.getByRole("heading", { name: "Replay result" })).toBeFocused();
  265 |   await expect(page.locator("[role=status][aria-live=polite]").filter({ hasText: /Replay complete: synthetic fixture only/ })).toHaveCount(1);
  266 |   await page.locator("#replay-horizon").focus();                                                              // move focus away, then re-run the identical question
  267 |   await run(page);
  268 |   await expect(page.getByRole("heading", { name: "Replay result" })).toBeFocused();
  269 |   await page.getByLabel("Time (India Standard Time)").fill("17:45");
  270 |   await expect(page.getByText(/choices above have changed since this result was produced/)).toBeVisible();
  271 | });
  272 | 
  273 | test("a failed archive status can be retried, and says why the form is disabled", async ({ page }) => {
  274 |   let failing = true;
  275 |   await backend(page, { "GET /capabilities": () => (failing ? { status: 503, body: error("ARCHIVE_NOT_ACTIVE") } : { body: fx.capabilities }) });
  276 |   await page.goto("/replay");
  277 |   await expect(page.locator("#archive").getByRole("alert")).toContainText(/archive is not active/);
  278 |   await expect(page.getByText(/unavailable until the archive status loads/)).toBeVisible();
  279 |   failing = false;
  280 |   await page.getByRole("button", { name: "Try again" }).click();
  281 |   await expect(page.locator("#archive")).toContainText("immutable dataset");
  282 |   await expect(page.getByRole("button", { name: "Replay this moment" })).toBeEnabled();                      // the archive is active again
  283 | });
  284 | 
  285 | test("percentiles are written plainly and values never use exponent notation", async ({ page }) => {
  286 |   await backend(page); await open(page); await ask(page); await run(page);
  287 |   const del = page.getByRole("region", { name: "Factor table" }).locator("tr", { hasText: "lst_del" });
  288 |   await expect(del).toContainText(/percentile \d+(\.\d)? of 100/);
  289 |   await expect(page.getByRole("region", { name: "Factor table" })).not.toContainText(/\de-\d/);
  290 |   await expect(page.getByRole("region", { name: "Factor table" })).not.toContainText(/\dth percentile/);
  291 | });
  292 | 
```